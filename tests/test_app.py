"""
Automatic tests. They run the real app against a THROW-AWAY database.

!! Never point these at your real Supabase database: every test run wipes and refills it. !!

Setup (once): create an empty local database and tell the tests where it is, e.g. in Git Bash:
    createdb library_test
    export TEST_DB_HOST=localhost TEST_DB_NAME=library_test TEST_DB_USER=postgres TEST_DB_PASSWORD=...
Run:
    python -m unittest discover -s tests -v
"""
import os
import pathlib
import re
import sys
import unittest

ROOT = pathlib.Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

if not os.environ.get("TEST_DB_NAME"):
    raise SystemExit("Set TEST_DB_HOST / TEST_DB_NAME / TEST_DB_USER / TEST_DB_PASSWORD first (see tests/test_app.py).")
if "supabase" in os.environ.get("TEST_DB_HOST", "").lower():
    raise SystemExit("Refusing to run tests on a Supabase database.")

# Point the app at the test database BEFORE importing it.
for key in ("HOST", "PORT", "NAME", "USER", "PASSWORD"):
    os.environ["DB_" + key] = os.environ.get("TEST_DB_" + key, "")
os.environ["SECRET_KEY"] = "test-secret"
os.environ["ALLOW_OPEN_REGISTRATION"] = "1"

import psycopg2  # noqa: E402
import app as library  # noqa: E402
import db  # noqa: E402


def reset_database():
    """Drop everything and rebuild it from the migration files and the sample data."""
    conn = psycopg2.connect(host=os.environ["DB_HOST"], port=os.environ.get("DB_PORT") or 5432,
                            dbname=os.environ["DB_NAME"], user=os.environ["DB_USER"],
                            password=os.environ["DB_PASSWORD"])
    conn.autocommit = True
    cur = conn.cursor()
    cur.execute("DROP SCHEMA public CASCADE; CREATE SCHEMA public;")
    migrations = ROOT / "migrations"
    cur.execute((migrations / "000_schema.sql").read_text(encoding="utf-8"))
    cur.execute((migrations / "001_staff.sql").read_text(encoding="utf-8"))
    seed = (migrations / "seed_sample_data.sql").read_text(encoding="utf-8")
    cur.execute(re.sub(r"^ROLLBACK;", "COMMIT;", seed, flags=re.M))   # the seed ends in ROLLBACK on purpose
    cur.execute((migrations / "002_safety_rules.sql").read_text(encoding="utf-8"))
    conn.close()


def query(sql, params=()):
    with db.get_cursor(read_only=True) as cur:
        cur.execute(sql, params)
        return cur.fetchall()


def one(sql, params=()):
    return query(sql, params)[0]["n"]


class LibraryTest(unittest.TestCase):
    def setUp(self):
        reset_database()
        self.client = library.app.test_client()

    # -- helpers
    def csrf(self):
        page = self.client.get("/").data.decode()        # every page carries the token in a <meta> tag
        return re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)

    def post(self, url, data=None, follow=True):
        data = dict(data or {})
        data["csrf_token"] = self.csrf()
        return self.client.post(url, data=data, follow_redirects=follow)

    def log_in(self):
        self.post("/register", {"login": "tester", "password": "correct horse battery",
                                "password2": "correct horse battery"})
        self.post("/login", {"login": "tester", "password": "correct horse battery"})

    def member_id(self, email):
        return one("SELECT member_id AS n FROM members WHERE email = %s", (email,))

    def book_id(self, title):
        return one("SELECT book_id AS n FROM books WHERE title = %s", (title,))


class AccessTests(LibraryTest):
    def test_catalog_is_public_but_staff_pages_are_not(self):
        self.assertEqual(self.client.get("/").status_code, 200)
        for url in ("/members", "/loans", "/fines", "/reservations", "/dashboard", "/staff", "/books/new"):
            response = self.client.get(url)
            self.assertEqual(response.status_code, 302, url)
            self.assertIn("/login", response.headers["Location"])

    def test_post_without_csrf_token_is_rejected(self):
        self.log_in()
        self.assertEqual(self.client.post("/members/new", data={"first_name": "A"}).status_code, 400)

    def test_wrong_password_does_not_log_in(self):
        self.log_in()
        other = library.app.test_client()
        page = other.get("/").data.decode()
        token = re.search(r'name="csrf-token" content="([^"]+)"', page).group(1)
        other.post("/login", data={"login": "tester", "password": "wrong", "csrf_token": token})
        self.assertEqual(other.get("/members").status_code, 302)

    def test_every_staff_page_opens(self):
        self.log_in()
        for url in ("/dashboard", "/members", "/members/new", "/loans", "/loans/new", "/fines",
                    "/reservations", "/reservations/new", "/staff", "/books/new", "/books/1", "/books/1/edit"):
            self.assertEqual(self.client.get(url).status_code, 200, url)


class LoanTests(LibraryTest):
    def test_checkout_then_return(self):
        self.log_in()
        member, book = self.member_id("anna.petrova@example.com"), self.book_id("The Martian")
        before = one("SELECT COUNT(*) AS n FROM loans WHERE return_date IS NULL")
        self.post("/loans/new", {"member_id": member, "book_id": book})
        self.assertEqual(one("SELECT COUNT(*) AS n FROM loans WHERE return_date IS NULL"), before + 1)
        loan_id = one("SELECT MAX(loan_id) AS n FROM loans")
        self.post(f"/loans/{loan_id}/return")
        self.assertEqual(one("SELECT COUNT(*) AS n FROM loans WHERE return_date IS NULL"), before)

    def test_database_refuses_two_active_loans_of_one_copy(self):
        copy = one("SELECT copy_id AS n FROM loans WHERE return_date IS NULL LIMIT 1")
        member = self.member_id("anna.petrova@example.com")
        with self.assertRaises(psycopg2.errors.UniqueViolation):
            with db.get_cursor() as cur:
                cur.execute("INSERT INTO loans (copy_id, member_id, due_date) VALUES (%s, %s, CURRENT_DATE + 5)",
                            (copy, member))

    def test_suspended_member_cannot_borrow(self):
        self.log_in()
        member = self.member_id("anna.petrova@example.com")
        self.post(f"/members/{member}/suspend")
        before = one("SELECT COUNT(*) AS n FROM loans")
        self.post("/loans/new", {"member_id": member, "book_id": self.book_id("The Martian")})
        self.assertEqual(one("SELECT COUNT(*) AS n FROM loans"), before)

    def test_renew_adds_days_once(self):
        self.log_in()
        member, book = self.member_id("anna.petrova@example.com"), self.book_id("The Martian")
        self.post("/loans/new", {"member_id": member, "book_id": book})
        loan_id = one("SELECT MAX(loan_id) AS n FROM loans")
        due = lambda: query("SELECT due_date FROM loans WHERE loan_id = %s", (loan_id,))[0]["due_date"]
        first = due()
        self.post(f"/loans/{loan_id}/renew")
        second = due()
        self.assertGreater(second, first)
        self.post(f"/loans/{loan_id}/renew")
        self.assertEqual(due(), second, "a loan may be renewed only once")


class ReservationTests(LibraryTest):
    def borrow_all_copies(self, title):
        """Every copy goes to a different member (one member can't hold two copies of the same book)."""
        book = self.book_id(title)
        borrowers = ["maria.garcia@example.com", "olga.i@example.com", "sofia.rossi@example.com"]
        copies = one("SELECT COUNT(*) AS n FROM book_copies WHERE book_id = %s AND status = 'available'", (book,))
        for email in borrowers[:copies]:
            self.post("/loans/new", {"member_id": self.member_id(email), "book_id": book})
        return book

    def test_returned_copy_is_held_for_first_in_queue(self):
        self.log_in()
        waiter = self.member_id("emily.chen@example.com")
        book = self.borrow_all_copies("The Hobbit")
        self.assertEqual(one("SELECT COUNT(*) AS n FROM book_copies WHERE book_id=%s AND status='available'", (book,)), 0)
        self.post("/reservations/new", {"member_id": waiter, "book_id": book})
        loan_id = one("SELECT MAX(loan_id) AS n FROM loans")
        self.post(f"/loans/{loan_id}/return")
        self.assertEqual(one("SELECT COUNT(*) AS n FROM book_copies WHERE book_id=%s AND status='reserved'", (book,)), 1)

        # somebody else cannot take the held copy
        other = self.member_id("anna.petrova@example.com")
        self.post("/loans/new", {"member_id": other, "book_id": book})
        self.assertEqual(one("SELECT COUNT(*) AS n FROM loans WHERE member_id = %s AND copy_id IN "
                             "(SELECT copy_id FROM book_copies WHERE book_id = %s)", (other, book)), 0)

        # the person who waited can, and their reservation becomes fulfilled
        self.post("/loans/new", {"member_id": waiter, "book_id": book})
        self.assertEqual(one("SELECT COUNT(*) AS n FROM reservations WHERE member_id=%s AND book_id=%s "
                             "AND status='fulfilled'", (waiter, book)), 1)

    def test_cancelling_releases_the_held_copy(self):
        self.log_in()
        waiter = self.member_id("emily.chen@example.com")
        book = self.borrow_all_copies("The Hobbit")
        self.post("/reservations/new", {"member_id": waiter, "book_id": book})
        self.post(f"/loans/{one('SELECT MAX(loan_id) AS n FROM loans')}/return")
        reservation = one("SELECT MAX(reservation_id) AS n FROM reservations")
        self.post(f"/reservations/{reservation}/cancel")
        self.assertEqual(one("SELECT COUNT(*) AS n FROM book_copies WHERE book_id=%s AND status='reserved'", (book,)), 0)

    def test_cannot_reserve_a_book_that_is_on_the_shelf(self):
        self.log_in()
        before = one("SELECT COUNT(*) AS n FROM reservations")
        self.post("/reservations/new", {"member_id": self.member_id("john.smith@example.com"),
                                        "book_id": self.book_id("The Martian")})
        self.assertEqual(one("SELECT COUNT(*) AS n FROM reservations"), before)


class FineAndMemberTests(LibraryTest):
    def test_pay_and_waive(self):
        self.log_in()
        unpaid = query("SELECT fine_id FROM fines WHERE status = 'unpaid' ORDER BY fine_id")
        self.assertGreaterEqual(len(unpaid), 2)
        self.post(f"/fines/{unpaid[0]['fine_id']}/pay")
        self.post(f"/fines/{unpaid[1]['fine_id']}/waive")
        statuses = {r["fine_id"]: r["status"] for r in query("SELECT fine_id, status FROM fines")}
        self.assertEqual(statuses[unpaid[0]["fine_id"]], "paid")
        self.assertEqual(statuses[unpaid[1]["fine_id"]], "waived")

    def test_add_member_and_reject_duplicate_email(self):
        self.log_in()
        form = {"first_name": "New", "last_name": "Person", "email": "new.person@example.com", "phone": ""}
        self.post("/members/new", form)
        self.post("/members/new", form)
        self.assertEqual(one("SELECT COUNT(*) AS n FROM members WHERE email = 'new.person@example.com'"), 1)

    def test_member_with_history_cannot_be_deleted(self):
        self.log_in()
        member = one("SELECT member_id AS n FROM loans LIMIT 1")
        self.post(f"/members/{member}/delete")
        self.assertEqual(one("SELECT COUNT(*) AS n FROM members WHERE member_id = %s", (member,)), 1)


class BookTests(LibraryTest):
    form = {"title": "Test Driven Book", "authors": "Jane Tester; Bob Builder", "isbn": "9789999999999",
            "publication_year": "2020", "description": "About testing.", "copies": "2"}

    def add_book(self, **changes):
        data = dict(self.form, **changes)
        data["category_id"] = one("SELECT MIN(category_id) AS n FROM categories")
        return self.post("/books/new", data)

    def test_add_book_with_authors_and_copies(self):
        self.log_in()
        self.add_book()
        book = self.book_id("Test Driven Book")
        self.assertEqual(one("SELECT COUNT(*) AS n FROM book_copies WHERE book_id = %s", (book,)), 2)
        self.assertEqual(one("SELECT COUNT(*) AS n FROM book_authors WHERE book_id = %s", (book,)), 2)

    def test_bad_input_is_rejected(self):
        self.log_in()
        for bad in ({"isbn": "abc"}, {"publication_year": "1200"}, {"authors": "Cher"}, {"title": ""}):
            self.add_book(**bad)
        self.assertEqual(one("SELECT COUNT(*) AS n FROM books WHERE isbn = '9789999999999'"), 0)

    def test_duplicate_isbn(self):
        self.log_in()
        self.add_book()
        self.add_book(title="Another")
        self.assertEqual(one("SELECT COUNT(*) AS n FROM books WHERE isbn = '9789999999999'"), 1)

    def test_book_with_history_cannot_be_deleted_but_new_one_can(self):
        self.log_in()
        loaned = one("SELECT bc.book_id AS n FROM loans l JOIN book_copies bc ON bc.copy_id = l.copy_id LIMIT 1")
        self.post(f"/books/{loaned}/delete")
        self.assertEqual(one("SELECT COUNT(*) AS n FROM books WHERE book_id = %s", (loaned,)), 1)
        self.add_book()
        fresh = self.book_id("Test Driven Book")
        self.post(f"/books/{fresh}/delete")
        self.assertEqual(one("SELECT COUNT(*) AS n FROM books WHERE book_id = %s", (fresh,)), 0)

    def test_cover_upload_checks_the_file_content(self):
        import storage
        self.assertEqual(storage.detect_image(b"\x89PNG\r\n\x1a\n" + b"0" * 20)[0], "png")
        self.assertEqual(storage.detect_image(b"\xff\xd8\xff\xe0" + b"0" * 20)[0], "jpg")
        self.assertIsNone(storage.detect_image(b"<script>alert(1)</script>"))


class SearchTests(LibraryTest):
    def test_text_search_and_description_search(self):
        titles = lambda html: html.count('class="book-card"')
        html = self.client.get("/?q=hobbit").data.decode()
        self.assertIn("The Hobbit", html)
        self.assertEqual(titles(html), 1)
        found = self.client.get("/find?q=a young wizard goes to a school of magic").data.decode()
        self.assertIn("Harry Potter", found)


if __name__ == "__main__":
    unittest.main()
