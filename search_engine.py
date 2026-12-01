"""
Search by DESCRIPTION: "a boy who goes to a school of magic" -> Harry Potter.

Two methods are combined:
  1. KEYWORDS - classic word matching (the BM25 formula) over title, author, category, description.
  2. MEANING  - a small language model turns the description and every book into lists of numbers
                ("embeddings"). Texts with similar meaning get similar numbers, so "a kid who goes to
                a magic school" can match a book that never uses the word "kid".
                This part needs the optional `fastembed` package. Without it, only keywords are used.
Each method makes its own ranking; they are merged ("reciprocal rank fusion"): a book ranked high
by either method, or by both, ends up first.

The book texts are remembered for 5 minutes (so a search needs no extra database query).
"""
import logging
import math
import os
import re
import threading
import time
from collections import Counter

from queries import BOOK_DATA_SQL

logger = logging.getLogger(__name__)

SEARCH_RESULTS = 6
SEARCH_CACHE_SECONDS = 300           # the book list is re-read at most this often
SEMANTIC_MARGIN = 0.12               # keep meaning-matches this close to the best one
LEXICAL_MIN_RATIO = 0.3              # drop keyword-matches much weaker than the best one
EMBEDDING_RETRY_SECONDS = 300        # after a failed model load, wait before trying again
EMBEDDING_MODEL_DEFAULT = "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2"

# Words that say nothing about WHICH book is meant ("a book about ...", "I want to read ...")
STOPWORDS = set("""
a about after all also am an and any are as at be because been before being but by can could
did do does doing for from had has have having he her here hers him his how i if in into is it
its just like me more most my no nor not of on one only or other our out over own same she
should so some such than that the their them then there these they this those through to too
under until up us very was we were what when where which while who whom why will with would
you your book books novel story stories read reading looking find want something kind called
named title author wrote written heard recall remember think really thing things also
""".split())

_WORD_RE = re.compile(r"[a-zа-яё0-9]+")


def stem(word):
    """Very light stemming so 'wizards' matches 'wizard' and 'hunting' matches 'hunt'."""
    for suffix in ("ingly", "edly", "ies", "ing", "ed", "es", "s", "ly"):
        if word.endswith(suffix) and len(word) - len(suffix) >= 3:
            return word[: -len(suffix)] + ("y" if suffix == "ies" else "")
    return word


def tokenize(text):
    return [stem(w) for w in _WORD_RE.findall((text or "").lower()) if w not in STOPWORDS and len(w) > 1]


class Bm25:
    """Ranks documents by how well their words match a query (the BM25 formula)."""

    def __init__(self, tokenized_docs, k1=1.5, b=0.75):
        self.k1, self.b = k1, b
        self.docs = [Counter(tokens) for tokens in tokenized_docs]
        self.lengths = [len(tokens) for tokens in tokenized_docs]
        self.avg_length = (sum(self.lengths) / len(self.lengths)) if self.lengths else 1.0
        document_frequency = Counter()
        for doc in self.docs:
            document_frequency.update(doc.keys())
        n = len(self.docs)
        self.idf = {
            word: math.log(1 + (n - count + 0.5) / (count + 0.5))
            for word, count in document_frequency.items()
        }

    def scores(self, query_tokens):
        """[(document number, score)] for documents that match at least one word, best first."""
        found = []
        for number, doc in enumerate(self.docs):
            score = 0.0
            for word in set(query_tokens):
                frequency = doc.get(word)
                if frequency:
                    length_part = 1 - self.b + self.b * self.lengths[number] / self.avg_length
                    score += self.idf[word] * frequency * (self.k1 + 1) / (frequency + self.k1 * length_part)
            if score > 0:
                found.append((number, score))
        found.sort(key=lambda pair: -pair[1])
        return found


_embedder = None
_embedder_failed_at = 0.0
_embedder_loading = False
_embedder_lock = threading.Lock()


def _load_embedder_in_background():
    """Runs in its own thread. The first download of the model can take minutes,
    so a web request must never wait for it."""
    global _embedder, _embedder_failed_at, _embedder_loading
    try:
        from fastembed import TextEmbedding

        name = os.environ.get("EMBEDDING_MODEL", EMBEDDING_MODEL_DEFAULT)
        started = time.perf_counter()
        logger.info("Loading search model '%s' (the first time it is downloaded; this can take minutes)...", name)
        model = TextEmbedding(model_name=name)
        with _embedder_lock:
            _embedder = model
        logger.info("Loaded search model in %.1fs", time.perf_counter() - started)
    except Exception as err:      # not installed, no internet for the first download, ...
        with _embedder_lock:
            _embedder_failed_at = time.time()
        logger.warning("Meaning-based search is off (%s: %s). Using keywords only.", type(err).__name__, err)
    finally:
        with _embedder_lock:
            _embedder_loading = False


def get_embedder():
    """The meaning model if it is ready, else None RIGHT AWAY (loading starts in the background)."""
    global _embedder_loading
    with _embedder_lock:
        if _embedder is not None:
            return _embedder
        recently_failed = _embedder_failed_at and time.time() - _embedder_failed_at < EMBEDDING_RETRY_SECONDS
        if not _embedder_loading and not recently_failed:
            _embedder_loading = True
            threading.Thread(target=_load_embedder_in_background, daemon=True).start()
        return None


def warm_up():
    """Call once at startup so the model is ready by the time somebody searches."""
    get_embedder()


_search_cache = {"at": 0.0, "index": None}
_search_lock = threading.Lock()


def build_search_index(cur):
    cur.execute(
        "SELECT book_id, title, description, category_name, authors_list "
        f"FROM ({BOOK_DATA_SQL}) AS bd ORDER BY book_id"
    )
    rows = cur.fetchall()
    return {
        "ids": [row["book_id"] for row in rows],
        # what the meaning model reads
        "docs": [
            ". ".join(part for part in (r["title"], r["authors_list"], r["category_name"], r["description"]) if part)
            for r in rows
        ],
        # keyword index: the title counts double
        "bm25": Bm25([
            tokenize(f"{r['title']} {r['title']} {r['authors_list'] or ''} {r['category_name'] or ''} {r['description'] or ''}")
            for r in rows
        ]),
        "embeddings": None,       # filled in the first time it is needed
    }


def get_search_index(cur):
    """Book texts are remembered for a few minutes; availability is always read fresh."""
    with _search_lock:
        if _search_cache["index"] is None or time.time() - _search_cache["at"] > SEARCH_CACHE_SECONDS:
            _search_cache["index"] = build_search_index(cur)
            _search_cache["at"] = time.time()
        return _search_cache["index"]


def _compute_embeddings(index, embedder):
    import numpy as np

    try:
        vectors = np.array(list(embedder.passage_embed(index["docs"])), dtype=np.float32)
        norms = np.linalg.norm(vectors, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        index["embeddings"] = vectors / norms
    except Exception:
        logger.exception("Could not compute book embeddings")
    finally:
        index["computing"] = False


def ensure_embeddings(index, embedder):
    """Number-vectors for every book. Computed once per index, in the background:
    until they are ready this returns None and the search uses keywords."""
    if index["embeddings"] is not None:
        return index["embeddings"]
    with _search_lock:
        if not index.get("computing") and index["docs"]:
            index["computing"] = True
            threading.Thread(target=_compute_embeddings, args=(index, embedder), daemon=True).start()
    return None


def rank_books(description, index):
    """Return ([book ids, best first], method) where method is 'meaning' or 'keywords'."""
    keyword_hits = index["bm25"].scores(tokenize(description))
    if keyword_hits:
        best_score = keyword_hits[0][1]
        keyword_hits = [(i, sc) for i, sc in keyword_hits if sc >= best_score * LEXICAL_MIN_RATIO]
    lexical = [i for i, _ in keyword_hits][:10]

    semantic, method = [], "keywords"
    try:
        embedder = get_embedder()
        matrix = ensure_embeddings(index, embedder) if embedder is not None else None
        if matrix is not None:
            import numpy as np

            query = np.array(next(iter(embedder.query_embed(description))), dtype=np.float32)
            query = query / (np.linalg.norm(query) or 1.0)
            similarity = matrix @ query
            order = np.argsort(-similarity)[:SEARCH_RESULTS]
            best = float(similarity[order[0]])
            semantic = [int(i) for i in order if float(similarity[i]) >= best - SEMANTIC_MARGIN]
            method = "meaning"
    except Exception:
        logger.exception("Meaning-based search failed; using keywords only")
        semantic, method = [], "keywords"

    # Reciprocal rank fusion: a book ranked high by either method (or both) goes first
    fused = {}
    for rank, number in enumerate(lexical):
        fused[number] = fused.get(number, 0.0) + 1.0 / (60 + rank)
    for rank, number in enumerate(semantic):
        fused[number] = fused.get(number, 0.0) + 1.0 / (60 + rank)
    ordered = sorted(fused, key=lambda number: -fused[number])[:SEARCH_RESULTS]
    return [index["ids"][number] for number in ordered], method