"""
Managing the collection (staff only): add and edit books, their authors, their physical copies,
and their cover picture. Customers only see the result in the catalog.
"""
import datetime
import re

import psycopg2
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

import storage
from db import get_cursor
from queries import BOOK_DATA_SQL
from security import check_csrf

bp = Blueprint("books", __name__)

ISBN_RE = re.compile(r"^[0-9Xx-]{10,17}$")
MAX_NEW_COPIES = 20


# ---------------------------------------------------------------- helpers
def parse_authors(text):
    """
    "J.K. Rowling; Ursula K. Le Guin" -> ([("J.K.", "Rowling"), ("Ursula K.", "Le Guin")], None)
    Authors are separated by ; or new lines. The LAST word is the last name, the rest the first name.
    (Two-word last names such as "Le Guin" are best written "Ursula K. Le Guin": see the note in the form.)
    Returns (list, error_message).
    """
    authors = []
    for chunk in re.split(r"[;\n]", text or ""):
        words = chunk.split()
        if not words:
            continue
        if len(words) < 2:
            return [], f'Write each author as "First Last". "{chunk.strip()}" has only one word.'
        authors.append((" ".join(words[:-1]), words[-1]))
    if not authors:
        return [], "Add at least one author."
    return authors, None


def validate_book(form, category_ids):
    """Check the form. Returns {field: error message}; empty means valid."""
    errors = {}
    if not form["title"]:
        errors["title"] = "Title is required."
    elif len(form["title"]) > 255:
        errors["title"] = "Title must be 255 characters or fewer."
    if not ISBN_RE.match(form["isbn"]):
        errors["isbn"] = "ISBN must be 10-17 characters: digits, X and hyphens."
    if form["publication_year"]:
        if not form["publication_year"].isdigit() or not 1500 <= int(form["publication_year"]) <= datetime.date.today().year:
            errors["publication_year"] = f"Year must be between 1500 and {datetime.date.today().year}."
    if not form["category_id"].isdigit() or int(form["category_id"]) not in category_ids:
        errors["category_id"] = "Choose a category."
    _, author_error = parse_authors(form["authors"])
    if author_error:
        errors["authors"] = author_error
    if len(form["description"]) > 1000:
        errors["description"] = "Description must be 1000 characters or fewer."
    return errors


def save_authors(cur, book_id, authors):
    """Replace the book's authors. An author who already exists is reused, not duplicated."""
    cur.execute("DELETE FROM book_authors WHERE book_id = %s", (book_id,))
    seen = set()
    for first, last in authors:
        cur.execute("SELECT author_id FROM authors WHERE lower(first_name) = lower(%s) "
                    "AND lower(last_name) = lower(%s) LIMIT 1", (first, last))
        row = cur.fetchone()
        if row:
            author_id = row["author_id"]
        else:
            cur.execute("INSERT INTO authors (first_name, last_name) VALUES (%s, %s) RETURNING author_id",
                        (first, last))
            author_id = cur.fetchone()["author_id"]
        if author_id not in seen:
            seen.add(author_id)
            cur.execute("INSERT INTO book_authors (book_id, author_id) VALUES (%s, %s)", (book_id, author_id))


def add_copies(cur, book_id, count):
    """Create `count` new physical copies with the next free inventory codes (LIB-0007-1, -2, ...)."""
    cur.execute("SELECT category_id FROM books WHERE book_id = %s", (book_id,))
    shelf = f"Shelf {cur.fetchone()['category_id']}"
    cur.execute("SELECT COUNT(*) AS n FROM book_copies WHERE book_id = %s", (book_id,))
    number = cur.fetchone()["n"]
    for _ in range(count):
        while True:                                   # find a code nobody uses yet
            number += 1
            code = f"LIB-{book_id:04d}-{number}"
            cur.execute("SELECT 1 FROM book_copies WHERE inventory_code = %s", (code,))
            if not cur.fetchone():
                break
        cur.execute("INSERT INTO book_copies (book_id, inventory_code, status, location_shelf) "
                    "VALUES (%s, %s, 'available', %s)", (book_id, code, shelf))


def get_categories(cur):
    cur.execute("SELECT category_id, category_name FROM categories ORDER BY category_name")
    return cur.fetchall()


FORM_FIELDS = ("title", "isbn", "publication_year", "category_id", "authors", "description")


# ---------------------------------------------------------------- add a book
@bp.route("/books/new", methods=["GET", "POST"])
def new_book():
    with get_cursor(read_only=True) as cur:
        categories = get_categories(cur)
    form = {field: "" for field in FORM_FIELDS}
    form["copies"] = "1"
    errors = {}

    if request.method == "POST":
        check_csrf()
        form = {field: request.form.get(field, "").strip() for field in FORM_FIELDS}
        form["copies"] = request.form.get("copies", "1").strip()
        errors = validate_book(form, {c["category_id"] for c in categories})
        if not (form["copies"].isdigit() and 0 <= int(form["copies"]) <= MAX_NEW_COPIES):
            errors["copies"] = f"Copies must be a number from 0 to {MAX_NEW_COPIES}."

        if not errors:
            authors, _ = parse_authors(form["authors"])
            try:
                with get_cursor() as cur:
                    cur.execute(
                        "INSERT INTO books (isbn, title, category_id, publication_year, description) "
                        "VALUES (%s, %s, %s, %s, %s) RETURNING book_id",
                        (form["isbn"], form["title"], int(form["category_id"]),
                         int(form["publication_year"]) if form["publication_year"] else None,
                         form["description"] or None))
                    book_id = cur.fetchone()["book_id"]
                    save_authors(cur, book_id, authors)
                    add_copies(cur, book_id, int(form["copies"]))
                flash(f'"{form["title"]}" was added.', "success")
                return redirect(url_for("books.show_book", book_id=book_id))
            except psycopg2.errors.UniqueViolation:
                errors["isbn"] = "A book with this ISBN already exists."

    return render_template("book_form.html", form=form, errors=errors, categories=categories, editing=None)


# ---------------------------------------------------------------- one book (staff view)
@bp.route("/books/<int:book_id>")
def show_book(book_id):
    with get_cursor(read_only=True) as cur:
        cur.execute(f"SELECT bd.*, (SELECT COUNT(*) FROM reservations WHERE book_id = bd.book_id) AS reservations_n "
                    f"FROM ({BOOK_DATA_SQL}) AS bd WHERE book_id = %s", (book_id,))
        book = cur.fetchone()
        if not book:
            abort(404)
        cur.execute("SELECT bc.copy_id, bc.inventory_code, bc.status, bc.location_shelf, "
                    "(SELECT COUNT(*) FROM loans l WHERE l.copy_id = bc.copy_id) AS loans_n "
                    "FROM book_copies bc WHERE bc.book_id = %s ORDER BY bc.copy_id", (book_id,))
        copies = cur.fetchall()

    ever_loaned = any(copy["loans_n"] > 0 for copy in copies)
    return render_template("book_detail.html", book=book, copies=copies,
                           can_delete=not ever_loaned and book["reservations_n"] == 0,
                           can_upload=storage.can_upload())


# ---------------------------------------------------------------- edit
@bp.route("/books/<int:book_id>/edit", methods=["GET", "POST"])
def edit_book(book_id):
    with get_cursor(read_only=True) as cur:
        categories = get_categories(cur)
        cur.execute(
            "SELECT b.book_id, b.title, b.isbn, b.publication_year, b.category_id, b.description, "
            "(SELECT string_agg(concat_ws(' ', a.first_name, a.last_name), '; ' ORDER BY a.last_name, a.first_name) "
            " FROM book_authors ba JOIN authors a ON a.author_id = ba.author_id WHERE ba.book_id = b.book_id) AS authors "
            "FROM books b WHERE b.book_id = %s", (book_id,))
        book = cur.fetchone()
    if not book:
        abort(404)

    form = {
        "title": book["title"], "isbn": book["isbn"],
        "publication_year": str(book["publication_year"] or ""), "category_id": str(book["category_id"]),
        "authors": book["authors"] or "", "description": book["description"] or "",
    }
    errors = {}

    if request.method == "POST":
        check_csrf()
        form = {field: request.form.get(field, "").strip() for field in FORM_FIELDS}
        errors = validate_book(form, {c["category_id"] for c in categories})
        if not errors:
            authors, _ = parse_authors(form["authors"])
            try:
                with get_cursor() as cur:
                    cur.execute(
                        "UPDATE books SET isbn = %s, title = %s, category_id = %s, publication_year = %s, "
                        "description = %s WHERE book_id = %s",
                        (form["isbn"], form["title"], int(form["category_id"]),
                         int(form["publication_year"]) if form["publication_year"] else None,
                         form["description"] or None, book_id))
                    save_authors(cur, book_id, authors)
                flash("Book details were saved.", "success")
                return redirect(url_for("books.show_book", book_id=book_id))
            except psycopg2.errors.UniqueViolation:
                errors["isbn"] = "Another book already has this ISBN."

    return render_template("book_form.html", form=form, errors=errors, categories=categories, editing=book)


# ---------------------------------------------------------------- copies
@bp.route("/books/<int:book_id>/copies/add", methods=["POST"])
def add_book_copies(book_id):
    check_csrf()
    count = request.form.get("count", 1, type=int)
    if not 1 <= count <= MAX_NEW_COPIES:
        flash(f"Add between 1 and {MAX_NEW_COPIES} copies at a time.", "warning")
        return redirect(url_for("books.show_book", book_id=book_id))
    with get_cursor() as cur:
        cur.execute("SELECT 1 FROM books WHERE book_id = %s", (book_id,))
        if not cur.fetchone():
            abort(404)
        add_copies(cur, book_id, count)
    flash(f"{count} cop{'y' if count == 1 else 'ies'} added.", "success")
    return redirect(url_for("books.show_book", book_id=book_id))


@bp.route("/copies/<int:copy_id>/status", methods=["POST"])
def set_copy_status(copy_id):
    """A copy that is on the shelf can be marked lost, and a lost copy can be found again."""
    check_csrf()
    wanted = request.form.get("status")
    if wanted not in ("lost", "available"):
        abort(400)
    needed_now = "available" if wanted == "lost" else "lost"
    with get_cursor() as cur:
        cur.execute("UPDATE book_copies SET status = %s WHERE copy_id = %s AND status = %s RETURNING book_id",
                    (wanted, copy_id, needed_now))
        row = cur.fetchone()
        if not row:
            cur.execute("SELECT book_id FROM book_copies WHERE copy_id = %s", (copy_id,))
            row = cur.fetchone()
            if not row:
                abort(404)
            flash("That copy can't be changed right now (it is on loan or held).", "warning")
        else:
            flash(f"The copy was marked {wanted}.", "success")
    return redirect(url_for("books.show_book", book_id=row["book_id"]))


@bp.route("/copies/<int:copy_id>/delete", methods=["POST"])
def delete_copy(copy_id):
    """A copy can only be deleted if it has never been lent (otherwise the history would be lost)."""
    check_csrf()
    with get_cursor() as cur:
        cur.execute("SELECT book_id, status, (SELECT COUNT(*) FROM loans WHERE copy_id = %s) AS loans_n "
                    "FROM book_copies WHERE copy_id = %s FOR UPDATE", (copy_id, copy_id))
        copy = cur.fetchone()
        if not copy:
            abort(404)
        if copy["loans_n"] == 0 and copy["status"] != "loaned":
            cur.execute("DELETE FROM book_copies WHERE copy_id = %s", (copy_id,))
            deleted = True
        else:
            deleted = False
    flash("The copy was deleted." if deleted else
          "This copy has loan history and can't be deleted. Mark it as lost instead.",
          "success" if deleted else "warning")
    return redirect(url_for("books.show_book", book_id=copy["book_id"]))


# ---------------------------------------------------------------- delete the book
@bp.route("/books/<int:book_id>/delete", methods=["POST"])
def delete_book(book_id):
    """Only a book that was never lent or reserved can be deleted."""
    check_csrf()
    with get_cursor() as cur:
        cur.execute("SELECT title FROM books WHERE book_id = %s FOR UPDATE", (book_id,))
        book = cur.fetchone()
        if not book:
            abort(404)
        cur.execute("SELECT (SELECT COUNT(*) FROM loans l JOIN book_copies bc ON bc.copy_id = l.copy_id "
                    "WHERE bc.book_id = %s) AS loans_n, "
                    "(SELECT COUNT(*) FROM reservations WHERE book_id = %s) AS reservations_n", (book_id, book_id))
        history = cur.fetchone()
        deleted = history["loans_n"] == 0 and history["reservations_n"] == 0
        if deleted:
            cur.execute("DELETE FROM book_authors WHERE book_id = %s", (book_id,))
            cur.execute("DELETE FROM book_copies WHERE book_id = %s", (book_id,))
            cur.execute("DELETE FROM books WHERE book_id = %s", (book_id,))
    if deleted:
        flash(f'"{book["title"]}" was deleted.', "success")
        return redirect(url_for("catalog.index"))
    flash("This book has loan or reservation history and can't be deleted.", "warning")
    return redirect(url_for("books.show_book", book_id=book_id))


# ---------------------------------------------------------------- cover picture
@bp.route("/books/<int:book_id>/cover", methods=["POST"])
def upload_cover(book_id):
    check_csrf()
    if not storage.can_upload():
        flash("Uploading covers needs SUPABASE_URL and SUPABASE_SERVICE_KEY in .env.", "warning")
        return redirect(url_for("books.show_book", book_id=book_id))
    upload = request.files.get("cover")
    data = upload.read(storage.MAX_COVER_BYTES + 1) if upload else b""
    kind = storage.detect_image(data)           # look at the real content, not the file name
    if not data:
        problem = "Choose a picture first."
    elif len(data) > storage.MAX_COVER_BYTES:
        problem = "The picture is bigger than 1 MB. Shrink it and try again."
    elif kind is None:
        problem = "Only JPEG, PNG or WebP pictures are accepted."
    else:
        problem = None

    if problem is None:
        with get_cursor(read_only=True) as cur:
            cur.execute("SELECT title FROM books WHERE book_id = %s", (book_id,))
            book = cur.fetchone()
        if not book:
            abort(404)
        extension, mime = kind
        file_name = f"{storage.slugify(book['title'])}.{extension}"
        problem = storage.upload_cover(file_name, data, mime)
        if problem is None:
            with get_cursor() as cur:
                cur.execute("UPDATE books SET cover_image_key = %s WHERE book_id = %s", (file_name, book_id))
            flash("The cover was uploaded.", "success")
            return redirect(url_for("books.show_book", book_id=book_id))
    flash(problem, "warning")
    return redirect(url_for("books.show_book", book_id=book_id))
