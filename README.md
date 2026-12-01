# MyLibrary: a library management website

Flask (Python) + PostgreSQL on Supabase. Staff log in (also by voice), manage books, members, loans,
reservations and fines. Visitors can browse the catalog and search it by describing a book out loud.

## Run it

```bash
python -m venv venv
source venv/Scripts/activate        # Git Bash on Windows (Linux/Mac: source venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env                # then fill in .env
python app.py                       # open http://127.0.0.1:5000
```

Database setup (Supabase SQL Editor, in this order, each file once):
1. `migrations/001_staff.sql`: the staff table
2. `migrations/002_safety_rules.sql`: rules the database enforces itself
3. `migrations/seed_sample_data.sql`: sample data (**wipes the tables**; ends with `ROLLBACK`, change it to `COMMIT` when the checks look right)

`migrations/000_schema.sql` creates the basic tables in a brand-new empty database (your Supabase already has them).

## Tests

```bash
createdb library_test                # a throw-away local database, NEVER your Supabase one
export TEST_DB_HOST=localhost TEST_DB_NAME=library_test TEST_DB_USER=postgres TEST_DB_PASSWORD=...
python -m unittest discover -s tests -v
```

## What is where

| Path | What it is |
|---|---|
| `app.py` | Start here: creates the app, login check, error pages |
| `routes/` | The pages, one file per topic (books, loans, members, ...) |
| `templates/` | The HTML (Jinja); `base.html` is the shared frame |
| `static/` | CSS and browser JavaScript (voice recording) |
| `db.py`, `queries.py`, `config.py`, `security.py`, `holds.py`, `storage.py`, `search_engine.py` | Helpers, each explained in the guide |
| `migrations/` | SQL files: the database is *not* versioned by Git, these are its history |
| `tests/` | Automatic tests |
| `docs/GUIDE.md` | **Read this to understand and defend the project** |
| `docs/DATABASE.md` | Database diagram and rules |

## Library rules (change in `config.py`)

Loan 14 days, max 5 books per member, fine $0.50 per late day, no borrowing with $10.00+ unpaid fines,
one renewal per loan (not when overdue or when someone is waiting).

## Known limits (be honest about them in the defense)

- **Voice login checks the words, not the voice.** Anyone who knows or records the spoken login and password can log in. It is a demo of speech recognition, not biometric security.
- Speech recognition (Whisper) and meaning-based search (fastembed) run on the server's CPU. The first request downloads the models and is slow. If a model is missing, the site still works: voice is off and search falls back to keywords.
- Staff accounts are all equal (no admin / librarian roles).
- No emails or automatic reminders; "expired" reservations are not expired automatically.
- Fines are created when a late book is returned, not daily while it is still out.
- Cover upload uses the Supabase service key, which must stay secret (`.env` only).
- Tests cover the server logic. The browser voice code and the real microphone are tested by hand.
