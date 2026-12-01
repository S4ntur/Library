"""Find a book by describing it (spoken or typed). The matching itself is in search_engine.py."""
from flask import Blueprint, render_template, request

from db import get_cursor
from queries import BOOK_DATA_SQL
from search_engine import get_search_index, rank_books
from security import client_ip, count_hit

bp = Blueprint("find", __name__)

MAX_CHARS = 400
SEARCHES_PER_MINUTE = 60     # per IP address


@bp.route("/find")
def find_books():
    description = " ".join(request.args.get("q", "").split())[:MAX_CHARS]
    results, method = [], None

    if description:
        if count_hit("find", client_ip(), 60) > SEARCHES_PER_MINUTE:
            return render_template("error.html", title="Slow down",
                                   message="Too many searches. Wait a minute and try again."), 429

        with get_cursor(read_only=True) as cur:          # usually no query: the book texts are cached
            index = get_search_index(cur)
        ids, method = rank_books(description, index)     # may load the model the first time
        if ids:
            with get_cursor(read_only=True) as cur:      # availability is always read fresh
                cur.execute(f"SELECT * FROM ({BOOK_DATA_SQL}) AS bd WHERE book_id = ANY(%s)", (ids,))
                by_id = {row["book_id"]: row for row in cur.fetchall()}
            results = [by_id[i] for i in ids if i in by_id]

    return render_template("find.html", description=description, results=results,
                           method=method, searched=bool(description))
