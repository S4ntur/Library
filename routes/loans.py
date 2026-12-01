"""
Lending: the list of loans, checking a book out, renewing it, and taking it back.

Everything that changes several tables at once (a checkout changes `loans` AND `book_copies`)
happens inside ONE get_cursor() block = one database transaction, so it either all happens or
none of it does.
"""
from decimal import Decimal

from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

import config
from db import escape_like, get_cursor, paginate
from holds import copy_status_after_return, release_unneeded_holds
from queries import LOANS_FROM, LOANS_SELECT
from security import check_csrf, safe_next

bp = Blueprint("loans", __name__)

# Only keys of these dictionaries reach the SQL text, never what the user typed.
LOAN_FILTERS = {
    "active": "l.return_date IS NULL",
    "overdue": "l.return_date IS NULL AND l.due_date < CURRENT_DATE",
    "returned": "l.return_date IS NOT NULL",
    "all": "TRUE",
}
LOAN_ORDER = {      # column names of the finished query
    "active": "due_date ASC, loan_id",
    "overdue": "due_date ASC, loan_id",
    "returned": "return_date DESC, loan_id DESC",
    "all": "loan_date DESC, loan_id DESC",
}


# ---------------------------------------------------------------- the list
@bp.route("/loans")
def list_loans():
    status = request.args.get("status", "active")
    if status not in LOAN_FILTERS:
        status = "active"
    search_query = request.args.get("q", "").strip()
    page = request.args.get("page", 1, type=int)

    conditions, params = [LOAN_FILTERS[status]], []
    if search_query:
        like = f"%{escape_like(search_query)}%"
        conditions.append("(b.title ILIKE %s OR m.first_name ILIKE %s OR m.last_name ILIKE %s "
                          "OR (m.first_name || ' ' || m.last_name) ILIKE %s OR bc.inventory_code ILIKE %s)")
        params.extend([like] * 5)
    where_sql = "WHERE " + " AND ".join(conditions)

    counts_sql = ("SELECT COUNT(*) FILTER (WHERE return_date IS NULL) AS active_n, "
                  "COUNT(*) FILTER (WHERE return_date IS NULL AND due_date < CURRENT_DATE) AS overdue_n FROM loans")
    with get_cursor(read_only=True) as cur:
        loans_data, total_loans, page, pages = paginate(
            cur,
            inner_sql=f"{LOANS_SELECT} {LOANS_FROM} {where_sql}",
            params=params,
            order_sql=LOAN_ORDER[status],
            page=page,
            per_page=config.LOANS_PER_PAGE,
            extra_sql=(", (SELECT COUNT(*) FROM loans WHERE return_date IS NULL) AS active_n"
                       ", (SELECT COUNT(*) FROM loans WHERE return_date IS NULL "
                       "AND due_date < CURRENT_DATE) AS overdue_n"),
        )
        if loans_data:
            counts = loans_data[0]
        else:
            cur.execute(counts_sql)
            counts = cur.fetchone()

    return render_template(
        "loans.html", loans=loans_data, status=status, search_query=search_query,
        tabs=[("active", "On loan", counts["active_n"]), ("overdue", "Overdue", counts["overdue_n"]),
              ("returned", "Returned", None), ("all", "All", None)],
        q_arg={"q": search_query} if search_query else {},
        total_loans=total_loans, page=page, pages=pages,
        query_args={k: v for k, v in request.args.items() if k != "page" and v},
    )


# ---------------------------------------------------------------- check out
def checkout_book(cur, member_id, book_id):
    """
    Lend one copy of a book to a member, inside the caller's transaction.
    Returns (error_message, None) when a rule says no, or (None, info) when it worked.
    """
    # --- the rules: each one can refuse ---
    cur.execute("SELECT first_name, last_name, status FROM members WHERE member_id = %s", (member_id,))
    member = cur.fetchone()
    if not member:
        return "That member doesn't exist.", None
    name = f"{member['first_name']} {member['last_name']}"
    if member["status"] != "active":
        return f"{name} is {member['status']} and can't borrow books.", None

    cur.execute("SELECT title FROM books WHERE book_id = %s", (book_id,))
    book = cur.fetchone()
    if not book:
        return "That book doesn't exist.", None

    cur.execute("SELECT COUNT(*) AS n FROM loans WHERE member_id = %s AND return_date IS NULL", (member_id,))
    if cur.fetchone()["n"] >= config.MAX_ACTIVE_LOANS:
        return f"{name} already has {config.MAX_ACTIVE_LOANS} books out, which is the limit.", None

    cur.execute("SELECT COALESCE(SUM(f.amount), 0) AS owed FROM fines f "
                "JOIN loans l ON l.loan_id = f.loan_id WHERE l.member_id = %s AND f.status = 'unpaid'",
                (member_id,))
    owed = cur.fetchone()["owed"]
    if owed >= config.MAX_UNPAID_FINES:
        return f"{name} owes ${owed:.2f} in unpaid fines and must pay before borrowing.", None

    cur.execute("SELECT 1 FROM loans l JOIN book_copies bc ON bc.copy_id = l.copy_id "
                "WHERE l.member_id = %s AND bc.book_id = %s AND l.return_date IS NULL", (member_id, book_id))
    if cur.fetchone():
        return f'{name} already has a copy of "{book["title"]}" on loan.', None

    # --- pick a copy: a free one, or a held one if this member is first in the reservation queue ---
    cur.execute("SELECT member_id FROM reservations WHERE book_id = %s AND status = 'pending' "
                "ORDER BY reservation_date, reservation_id LIMIT 1", (book_id,))
    first_in_queue = cur.fetchone()
    is_first = first_in_queue is not None and first_in_queue["member_id"] == member_id

    # FOR UPDATE SKIP LOCKED: if another librarian is lending this copy right now, skip it.
    cur.execute("SELECT copy_id FROM book_copies "
                "WHERE book_id = %s AND (status = 'available' OR (status = 'reserved' AND %s)) "
                "ORDER BY (status = 'reserved') DESC, copy_id LIMIT 1 FOR UPDATE SKIP LOCKED",
                (book_id, is_first))
    copy = cur.fetchone()
    if not copy:
        return f'No copy of "{book["title"]}" is available for {name} right now.', None

    # --- do it ---
    cur.execute("INSERT INTO loans (copy_id, member_id, loan_date, due_date) "
                "VALUES (%s, %s, CURRENT_DATE, CURRENT_DATE + %s) "
                "RETURNING TO_CHAR(due_date, 'Mon DD, YYYY') AS due_label",
                (copy["copy_id"], member_id, config.LOAN_DAYS))
    due_label = cur.fetchone()["due_label"]
    cur.execute("UPDATE book_copies SET status = 'loaned' WHERE copy_id = %s", (copy["copy_id"],))

    # The member's own reservation for this book is now fulfilled
    cur.execute("UPDATE reservations SET status = 'fulfilled' WHERE reservation_id = ("
                "SELECT reservation_id FROM reservations WHERE book_id = %s AND member_id = %s "
                "AND status = 'pending' ORDER BY reservation_date, reservation_id LIMIT 1)",
                (book_id, member_id))
    release_unneeded_holds(cur, book_id)

    return None, {"member_name": name, "title": book["title"], "due_label": due_label}


@bp.route("/loans/new", methods=["GET", "POST"])
def new_loan():
    errors = []
    selected = {"member_id": request.args.get("member_id", type=int),
                "book_id": request.args.get("book_id", type=int)}

    if request.method == "POST":
        check_csrf()
        selected = {"member_id": request.form.get("member_id", type=int),
                    "book_id": request.form.get("book_id", type=int)}
        if not selected["member_id"]:
            errors.append("Choose a member.")
        if not selected["book_id"]:
            errors.append("Choose a book.")

        if not errors:
            with get_cursor() as cur:
                error, info = checkout_book(cur, selected["member_id"], selected["book_id"])
            if error:
                errors.append(error)
            else:
                flash(f'"{info["title"]}" was checked out to {info["member_name"]}. '
                      f'Due back {info["due_label"]}.', "success")
                return redirect(url_for("loans.list_loans"))

    with get_cursor(read_only=True) as cur:
        cur.execute("SELECT member_id, first_name, last_name, email FROM members "
                    "WHERE status = 'active' ORDER BY last_name, first_name")
        member_options = cur.fetchall()
        cur.execute("""
            SELECT b.book_id, b.title,
                   (SELECT string_agg(concat_ws(' ', a.first_name, a.last_name), ', '
                                      ORDER BY a.last_name, a.first_name)
                    FROM book_authors ba JOIN authors a ON a.author_id = ba.author_id
                    WHERE ba.book_id = b.book_id) AS authors_list,
                   COUNT(*) FILTER (WHERE bc.status = 'available') AS available_copies,
                   COUNT(*) FILTER (WHERE bc.status = 'reserved') AS held_copies
            FROM books b
            JOIN book_copies bc ON bc.book_id = b.book_id AND bc.status IN ('available', 'reserved')
            GROUP BY b.book_id, b.title
            ORDER BY b.title
        """)
        book_options = cur.fetchall()

    return render_template("loan_form.html", errors=errors, selected=selected,
                           member_options=member_options, book_options=book_options,
                           loan_days=config.LOAN_DAYS, max_loans=config.MAX_ACTIVE_LOANS)


# ---------------------------------------------------------------- renew
@bp.route("/loans/<int:loan_id>/renew", methods=["POST"])
def renew_loan(loan_id):
    """Give a member LOAN_DAYS more days, once, if the book isn't late and nobody is waiting for it."""
    check_csrf()
    with get_cursor() as cur:
        cur.execute(
            "SELECT l.return_date, (l.due_date - l.loan_date) AS days_given, "
            "(CURRENT_DATE > l.due_date) AS is_overdue, b.book_id, b.title, m.status AS member_status, "
            "(SELECT COUNT(*) FROM reservations r WHERE r.book_id = b.book_id AND r.status = 'pending') AS waiting "
            "FROM loans l JOIN book_copies bc ON bc.copy_id = l.copy_id "
            "JOIN books b ON b.book_id = bc.book_id JOIN members m ON m.member_id = l.member_id "
            "WHERE l.loan_id = %s FOR UPDATE OF l", (loan_id,))
        loan = cur.fetchone()
        if not loan:
            abort(404)

        if loan["return_date"] is not None:
            problem = "That book was already returned."
        elif loan["is_overdue"]:
            problem = "An overdue book can't be renewed. Return it first."
        elif loan["days_given"] > config.LOAN_DAYS:
            problem = "This loan was already renewed once."
        elif loan["member_status"] != "active":
            problem = "A suspended member can't renew."
        elif loan["waiting"] > 0:
            problem = "Somebody has reserved this book, so it can't be renewed."
        else:
            problem = None
            cur.execute("UPDATE loans SET due_date = due_date + %s WHERE loan_id = %s "
                        "RETURNING TO_CHAR(due_date, 'Mon DD, YYYY') AS due_label", (config.LOAN_DAYS, loan_id))
            new_due = cur.fetchone()["due_label"]

    if problem:
        flash(problem, "warning")
    else:
        flash(f'"{loan["title"]}" was renewed. New due date: {new_due}.', "success")
    return redirect(safe_next(request.form.get("next")) or url_for("loans.list_loans"))


# ---------------------------------------------------------------- return
@bp.route("/loans/<int:loan_id>/return", methods=["POST"])
def return_loan(loan_id):
    check_csrf()
    with get_cursor() as cur:
        cur.execute(
            "SELECT l.copy_id, l.return_date, GREATEST(CURRENT_DATE - l.due_date, 0) AS days_late, "
            "bc.book_id, b.title, m.first_name, m.last_name "
            "FROM loans l JOIN book_copies bc ON bc.copy_id = l.copy_id "
            "JOIN books b ON b.book_id = bc.book_id JOIN members m ON m.member_id = l.member_id "
            "WHERE l.loan_id = %s FOR UPDATE OF l", (loan_id,))
        loan = cur.fetchone()
        if not loan:
            abort(404)
        if loan["return_date"] is not None:
            flash("That book was already returned.", "warning")
            return redirect(url_for("loans.list_loans"))

        cur.execute("UPDATE loans SET return_date = CURRENT_DATE WHERE loan_id = %s", (loan_id,))
        # If somebody is waiting for this book, the copy is held for them instead of going on the shelf
        new_status = copy_status_after_return(cur, loan["book_id"])
        cur.execute("UPDATE book_copies SET status = %s WHERE copy_id = %s", (new_status, loan["copy_id"]))

        fine = Decimal("0")
        days_late = loan["days_late"]
        if days_late > 0 and config.FINE_PER_DAY > 0:
            fine = config.FINE_PER_DAY * days_late
            cur.execute("INSERT INTO fines (loan_id, amount, issued_date, status) "
                        "VALUES (%s, %s, CURRENT_DATE, 'unpaid')", (loan_id, fine))

    message = f'"{loan["title"]}" was returned by {loan["first_name"]} {loan["last_name"]}.'
    category = "success"
    if fine > 0:
        message += f" It was {days_late} day{'' if days_late == 1 else 's'} late, so a ${fine:.2f} fine was added."
        category = "warning"
    if new_status == "reserved":
        message += " The copy is now held for the next member in the reservation queue."
    flash(message, category)
    return redirect(safe_next(request.form.get("next")) or url_for("loans.list_loans"))
