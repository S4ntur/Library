# MyLibrary: technical documentation

Contents: 1. Architecture · 2. Database (see also `DATABASE.md`) · 3. Frontend–backend interaction ·
4. API endpoints · 5. Database configuration · 6. Installation, dependencies, environment variables ·
7. Deployment · 8. Testing procedure and results

---

## 1. Architecture

```mermaid
flowchart LR
    subgraph Browser["Frontend (browser)"]
        HTML["HTML pages + CSS<br/>(Jinja templates)"]
        JS["JavaScript<br/>(microphone recording)"]
    end
    subgraph Server["Backend (Python, Flask)"]
        APP["app.py<br/>login check, error pages"]
        ROUTES["routes/*.py<br/>one blueprint per area"]
        DB["db.py<br/>connection pool, transactions"]
        AI["Whisper + search model"]
    end
    PG[("PostgreSQL<br/>on Supabase")]
    ST[("Supabase Storage<br/>book covers")]

    HTML -- "HTTP GET / POST (forms)" --> APP
    JS -- "POST /transcribe (audio) → JSON" --> APP
    APP --> ROUTES
    ROUTES --> DB
    DB -- "SQL via psycopg2" --> PG
    ROUTES -- "HTTPS upload" --> ST
    ROUTES --> AI
    ROUTES -- "HTML page" --> HTML
    HTML -- "img src" --> ST
```

| Module | Role |
|---|---|
| `app.py` | Creates the Flask app, registers all blueprints, checks login before every request (`require_login`), error pages |
| `config.py` | Reads `.env`; library rules (loan days, limits, fine per day) |
| `db.py` | Connection pool, `get_cursor()` (one transaction per block), `paginate()` |
| `queries.py` | Shared SQL used by several pages |
| `security.py` | CSRF token, safe redirects, login-attempt counters |
| `holds.py` | Reservation queue: which returned copies are held |
| `storage.py` | Cover upload to Supabase Storage, image type check |
| `search_engine.py` | Describe-a-book search (keywords + meaning) |
| `routes/` | Pages: `auth`, `catalog`, `dashboard`, `books`, `members`, `loans`, `reservations`, `fines`, `staff`, `find`, `voice` |
| `templates/` | Jinja HTML; `base.html` is the shared layout |
| `static/` | `style.css`, voice JavaScript |
| `migrations/` | SQL: schema, staff table, safety rules, sample data |
| `tests/` | Automated tests |

## 2. Database

ER diagram, every table, keys, constraints and normalization: see [`DATABASE.md`](DATABASE.md).
Schema as SQL: `migrations/000_schema.sql`, `001_staff.sql`, `002_safety_rules.sql`.

**DBMS:** PostgreSQL (hosted by Supabase). Chosen because the data is relational (many linked
entities), and PostgreSQL offers foreign keys, CHECK and UNIQUE constraints, partial indexes,
transactions (ACID) and row locking (`SELECT ... FOR UPDATE`).

**Consistency:**
- Every change of several tables happens in one transaction (`db.get_cursor()`): COMMIT on success,
  ROLLBACK on any error.
- Constraints in the database are the final check, independent of the Python code.

**Concurrency:** checkout picks a copy with `SELECT ... FOR UPDATE SKIP LOCKED`, so two concurrent
checkouts never take the same copy; the partial unique index `one_active_loan_per_copy` is a second
safety net. Return, renew and status changes lock the row they change (`FOR UPDATE`). Paying a fine is
one conditional UPDATE (`WHERE status = 'unpaid'`), so it cannot happen twice.

## 3. Frontend–backend interaction

The application uses **server-side rendering**:
1. The browser sends an HTTP request: **GET** to read (open a page, search, change page) or **POST**
   to change data (all forms that change data use POST).
2. Flask matches the URL to a route function. `require_login` runs first; every POST checks the
   CSRF token.
3. The route runs SQL through `db.py` and renders a Jinja template into a complete HTML page.
4. After a successful POST the server answers with a **redirect** (Post/Redirect/Get), so refreshing
   the page does not repeat the action. A one-time message (`flash`) is shown on the next page.

The only JSON endpoint is `POST /transcribe`: JavaScript records the microphone, converts it to a 16 kHz
WAV file and sends it with `fetch()` (CSRF token in the `X-CSRF-Token` header); the server answers
`{"text": "..."}` or an error.

The session (who is logged in) is a cookie signed with `SECRET_KEY` (`HttpOnly`, `SameSite=Lax`,
8 hours).

## 4. API endpoints

"Public" = works without login. All other endpoints require a staff login. All POST endpoints require
the CSRF token.

### Authentication
| Method | URL | Function | What it does | Database |
|---|---|---|---|---|
| GET, POST | `/login` | `auth.login` | Login form; checks login and password (typed or spoken). **Public** | SELECT staff |
| GET, POST | `/register` | `auth.register` | Create a staff account (only the first account is open to anyone). **Public** | INSERT staff |
| POST | `/logout` | `auth.logout` | Ends the session | none |

### Catalog and search
| Method | URL | Function | What it does | Database |
|---|---|---|---|---|
| GET | `/` | `catalog.index` | Catalog: search, category and availability filters, sorting, pages. **Public** | SELECT books + joins |
| GET | `/find?q=` | `find.find_books` | Find a book by describing it. **Public** | SELECT books |
| POST | `/transcribe` | `voice.transcribe` | Audio → text (Whisper), JSON answer. **Public** (rate-limited) | none |
| GET | `/dashboard` | `dashboard.home` | Statistics and most overdue loans | SELECT (two queries) |

### Books and copies
| Method | URL | Function | What it does | Database |
|---|---|---|---|---|
| GET, POST | `/books/new` | `books.new_book` | Add a book with authors and copies | INSERT books, authors, book_authors, book_copies |
| GET | `/books/<book_id>` | `books.show_book` | Book page with its copies | SELECT |
| GET, POST | `/books/<book_id>/edit` | `books.edit_book` | Edit a book | UPDATE books, book_authors |
| POST | `/books/<book_id>/copies/add` | `books.add_book_copies` | Add copies | INSERT book_copies |
| POST | `/copies/<copy_id>/status` | `books.set_copy_status` | Mark a copy lost / found | UPDATE book_copies |
| POST | `/copies/<copy_id>/delete` | `books.delete_copy` | Delete a copy that was never lent | DELETE book_copies |
| POST | `/books/<book_id>/delete` | `books.delete_book` | Delete a book with no loan history | DELETE |
| POST | `/books/<book_id>/cover` | `books.upload_cover` | Upload a cover (JPEG/PNG/WebP, ≤ 1 MB) | Storage + UPDATE books |

### Members
| Method | URL | Function | What it does | Database |
|---|---|---|---|---|
| GET | `/members` | `members.list_members` | List, search, status filter | SELECT + joins |
| GET, POST | `/members/new` | `members.new_member` | Add a member | INSERT members |
| GET | `/members/<member_id>` | `members.show_member` | Member page: loans, reservations, fines | SELECT |
| GET, POST | `/members/<member_id>/edit` | `members.edit_member` | Edit a member | UPDATE members |
| POST | `/members/<member_id>/suspend` | `members.suspend_member` | Suspend | UPDATE members |
| POST | `/members/<member_id>/reactivate` | `members.reactivate_member` | Reactivate | UPDATE members |
| POST | `/members/<member_id>/fines/pay` | `members.pay_all_fines` | Mark all unpaid fines paid | UPDATE fines |
| POST | `/members/<member_id>/delete` | `members.delete_member` | Delete a member with no history | DELETE members |

### Loans
| Method | URL | Function | What it does | Database |
|---|---|---|---|---|
| GET | `/loans?status=` | `loans.list_loans` | On loan / overdue / returned / all | SELECT + joins |
| GET, POST | `/loans/new` | `loans.new_loan` | Check out a book (all rules, one transaction) | SELECT … FOR UPDATE, INSERT loans, UPDATE book_copies, reservations |
| POST | `/loans/<loan_id>/renew` | `loans.renew_loan` | Extend once by 14 days | UPDATE loans |
| POST | `/loans/<loan_id>/return` | `loans.return_loan` | Return; fine if late; hold copy for queue | UPDATE loans, book_copies; INSERT fines |

### Reservations and fines
| Method | URL | Function | What it does | Database |
|---|---|---|---|---|
| GET | `/reservations?status=` | `reservations.list_reservations` | Queue with positions | SELECT |
| GET, POST | `/reservations/new` | `reservations.new_reservation` | Reserve a book with no free copy | INSERT reservations |
| POST | `/reservations/<id>/cancel` | `reservations.cancel_reservation` | Cancel; release a held copy | UPDATE reservations, book_copies |
| GET | `/fines?status=` | `fines.list_fines` | Unpaid / paid / waived | SELECT + joins |
| POST | `/fines/<fine_id>/pay` | `fines.pay_fine` | Mark paid | UPDATE fines |
| POST | `/fines/<fine_id>/waive` | `fines.waive_fine` | Waive | UPDATE fines |

### Staff
| Method | URL | Function | What it does | Database |
|---|---|---|---|---|
| GET | `/staff` | `staff.list_staff` | Staff accounts | SELECT staff |
| POST | `/staff/<staff_id>/delete` | `staff.delete_staff` | Delete another staff account (not your own) | DELETE staff |

### Errors
| Situation | Response |
|---|---|
| Not logged in | Redirect to `/login?next=...` (GET) or to `/login` with a message (POST) |
| Missing or wrong CSRF token, bad form | 400 page |
| Unknown URL or id | 404 page |
| Request over 2 MB | 413 page (JSON for `/transcribe`) |
| Any database error / database unavailable | Transaction rolled back, error logged, 500 page "We couldn't reach the database" |

## 5. Database configuration

- Connection: `psycopg2` (PostgreSQL driver), no ORM, parameterised SQL (`%s`).
- Settings from `.env`: `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`.
- Supabase: use the **Session pooler** values (Supabase → Connect → Session pooler; port 5432, user
  `postgres.<project id>`), because the direct host is IPv6-only.
- `db.py` keeps a `ThreadedConnectionPool` of 1–10 connections; a connection idle for over 2 minutes is
  tested with `SELECT 1` before use; broken ones are replaced (3 attempts).
- Row Level Security is enabled on all tables, so Supabase's public REST API cannot read them; the app
  connects as the database owner.
- Set up a new database by running, in order: `000_schema.sql` (only for an empty database),
  `001_staff.sql`, `002_safety_rules.sql`, optionally `seed_sample_data.sql` (wipes the tables).

## 6. Installation, dependencies, environment variables

```bash
git clone <repository>
cd library_project
python -m venv venv
source venv/Scripts/activate      # Windows Git Bash (Linux/Mac: source venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env              # fill in the values
python app.py                     # http://127.0.0.1:5000
```

| Dependency | Why |
|---|---|
| flask | Web framework |
| psycopg2-binary | PostgreSQL driver |
| python-dotenv | Reads `.env` |
| numpy | Audio and vector maths |
| faster-whisper | Speech recognition (voice login) |
| fastembed | Meaning-based search |

| Variable | Required | Meaning |
|---|---|---|
| `SECRET_KEY` | yes | Signs session cookies. Generate: `python -c "import secrets; print(secrets.token_hex(32))"` |
| `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD` | yes | Database connection |
| `SUPABASE_URL` | for covers | `https://<project>.supabase.co` |
| `SUPABASE_SERVICE_KEY` | for covers | Supabase secret key (server only) |
| `COVER_BUCKET` | no | Storage bucket, default `book-covers` |
| `ALLOW_OPEN_REGISTRATION` | no | `1` lets anyone register (demo only) |
| `COOKIE_SECURE` | no | `1` when served over HTTPS |
| `FLASK_DEBUG` | no | `1` for development only |
| `WHISPER_MODEL` | no | Whisper model size, default `base` |

`.env` is listed in `.gitignore`; no password or key is committed.

## 7. Deployment

Currently the app runs on a developer machine (`python app.py`, Flask development server) and connects
to the cloud database on Supabase. For production we would:
- run it with a production WSGI server (for example `waitress` on Windows or `gunicorn` on Linux) behind
  HTTPS, with `COOKIE_SECURE=1` and `FLASK_DEBUG` off;
- set the environment variables on the server instead of a `.env` file;
- give the server enough memory for the Whisper and search models (they load once at start).

## 8. Testing procedure and results

**Procedure.** The tests start the real application against a throw-away local PostgreSQL database.
Before each test the database is dropped and rebuilt from the migration files and the sample data, so
each test starts from the same state. Never point the tests at the real Supabase database (the test file
refuses a Supabase host).

```bash
createdb library_test
export TEST_DB_HOST=localhost TEST_DB_NAME=library_test TEST_DB_USER=postgres TEST_DB_PASSWORD=...
python -m unittest discover -s tests -v
```

**Results (last run): 20 tests, all passed (about 8 seconds).**

| Group | Tests |
|---|---|
| Access | catalog public, staff pages need login · POST without CSRF token rejected · wrong password doesn't log in · every staff page opens |
| Loans | checkout then return · database refuses two active loans of one copy · suspended member can't borrow · renewal works only once |
| Reservations | returned copy is held for the first in the queue (others can't take it) · cancelling releases the held copy · can't reserve a book that is on the shelf |
| Fines and members | pay and waive · add member, duplicate email rejected · member with history can't be deleted |
| Books | add book with authors and copies · bad input rejected (ISBN, year, author, title) · duplicate ISBN rejected · book with history can't be deleted, new one can · cover upload checks the real file type |
| Search | title search and describe-a-book search find the right book |

**Manual tests** (not automated): voice login and voice search with a real microphone, cover upload to
Supabase Storage, and the full demo flow on the real database. All were checked by hand on the team's
setup.
