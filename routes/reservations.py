"""
Reservations: a waiting queue for books that have no free copy.

How it works:
1. A member reserves a book that has no available copy -> status 'pending' (they join the queue).
2. When a copy of that book is returned and somebody is waiting, the copy is HELD
   (status 'reserved') for the queue instead of going back on the shelf. See holds.py.
3. The first member in the queue checks the book out -> their reservation becomes 'fulfilled'.
4. A reservation can be cancelled at any time while pending (a held copy is then released).
"""
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

import config
from db import get_cursor, paginate
from holds import release_unneeded_holds
from security import check_csrf, safe_next

bp = Blueprint("reservations", __name__)

# Every reservation with its book, its member, its place in the queue, and how many copies are held.
RESERVATIONS_SQL = """
    SELECT r.reservation_id, r.status, r.reservation_date, r.book_id,
           TO_CHAR(r.reservation_date, 'Mon DD, YYYY') AS date_label,
           b.title, m.member_id, m.first_name, m.last_name,
           CASE WHEN r.status = 'pending' THEN
               (SELECT COUNT(*) FROM reservations r2
                WHERE r2.book_id = r.book_id AND r2.status = 'pending'
                  AND (r2.reservation_date, r2.reservation_id) <= (r.reservation_date, r.reservation_id))
           END AS queue_position,
           (SELECT COUNT(*) FROM book_copies bc
            WHERE bc.book_id = r.book_id AND bc.status = 'reserved') AS held_copies
    FROM reservations r
    JOIN books b ON b.book_id = r.book_id
    JOIN members m ON m.member_id = r.member_id
"""

# Only keys of these dictionaries reach the SQL text.
FILTERS = {
    "pending": "r.status = 'pending'",
    "fulfilled": "r.status = 'fulfilled'",
    "cancelled": "r.status IN ('cancelled', 'expired')",
    "all": "TRUE",
}
ORDER = {
    "pending": "reservation_date, reservation_id",          # oldest first = the queue order
    "fulfilled": "reservation_date DESC, reservation_id DESC",
    "cancelled": "reservation_date DESC, reservation_id DESC",
    "all": "reservation_date DESC, reservation_id DESC",
}


@bp.route("/reservations")
def list_reservations():
    status = request.args.get("status", "pending")
    if status not in FILTERS:
        status = "pending"
    page = request.args.get("page", 1, type=int)

    with get_cursor(read_only=True) as cur:
        rows, total, page, pages = paginate(
            cur,
            inner_sql=f"{RESERVATIONS_SQL} WHERE {FILTERS[status]}",
            params=[],
            order_sql=ORDER[status],
            page=page,
            per_page=config.RESERVATIONS_PER_PAGE,
            extra_sql=", (SELECT COUNT(*) FROM reservations WHERE status = 'pending') AS pending_n",
        )
        if rows:
            pending_n = rows[0]["pending_n"]
        else:
            cur.execute("SELECT COUNT(*) AS n FROM reservations WHERE status = 'pending'")
            pending_n = cur.fetchone()["n"]

    return render_template(
        "reservations.html", reservations=rows, status=status,
        tabs=[("pending", "Waiting", pending_n), ("fulfilled", "Fulfilled", None),
              ("cancelled", "Cancelled", None), ("all", "All", None)],
        total=total, page=page, pages=pages,
        query_args={k: v for k, v in request.args.items() if k != "page" and v},
    )


def reservation_problem(cur, member_id, book_id):
    """The rules for a new reservation. Returns an error message, or None if it is allowed."""
    cur.execute("SELECT first_name, last_name, status FROM members WHERE member_id = %s", (member_id,))
    member = cur.fetchone()
    if not member:
        return "That member doesn't exist."
    name = f"{member['first_name']} {member['last_name']}"
    if member["status"] != "active":
        return f"{name} is {member['status']} and can't reserve books."

    cur.execute("SELECT title FROM books WHERE book_id = %s", (book_id,))
    book = cur.fetchone()
    if not book:
        return "That book doesn't exist."
    title = book["title"]

    cur.execute("SELECT COUNT(*) FILTER (WHERE status = 'available') AS free, COUNT(*) AS total "
                "FROM book_copies WHERE book_id = %s", (book_id,))
    copies = cur.fetchone()
    if copies["total"] == 0:
        return f'"{title}" has no copies, so it cannot be reserved.'
    if copies["free"] > 0:
        return f'A copy of "{title}" is available now. Check it out instead of reserving it.'

    cur.execute("SELECT 1 FROM loans l JOIN book_copies bc ON bc.copy_id = l.copy_id "
                "WHERE l.member_id = %s AND bc.book_id = %s AND l.return_date IS NULL", (member_id, book_id))
    if cur.fetchone():
        return f'{name} already has "{title}" on loan.'

    cur.execute("SELECT 1 FROM reservations WHERE member_id = %s AND book_id = %s AND status = 'pending'",
                (member_id, book_id))
    if cur.fetchone():
        return f'{name} is already waiting for "{title}".'
    return None


@bp.route("/reservations/new", methods=["GET", "POST"])
def new_reservation():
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
                problem = reservation_problem(cur, selected["member_id"], selected["book_id"])
                if problem is None:
                    cur.execute("INSERT INTO reservations (book_id, member_id, reservation_date, status) "
                                "VALUES (%s, %s, CURRENT_DATE, 'pending') RETURNING "
                                "(SELECT COUNT(*) FROM reservations WHERE book_id = %s AND status = 'pending') AS ahead",
                                (selected["book_id"], selected["member_id"], selected["book_id"]))
                    waiting = cur.fetchone()["ahead"] + 1
            if problem:
                errors.append(problem)
            else:
                flash(f"Reservation saved. The member is number {waiting} in the queue.", "success")
                return redirect(url_for("reservations.list_reservations"))

    with get_cursor(read_only=True) as cur:
        cur.execute("SELECT member_id, first_name, last_name, email FROM members "
                    "WHERE status = 'active' ORDER BY last_name, first_name")
        member_options = cur.fetchall()
        # Only books that have copies but none free can be reserved
        cur.execute("""
            SELECT b.book_id, b.title
            FROM books b
            WHERE EXISTS (SELECT 1 FROM book_copies WHERE book_id = b.book_id)
              AND NOT EXISTS (SELECT 1 FROM book_copies WHERE book_id = b.book_id AND status = 'available')
            ORDER BY b.title
        """)
        book_options = cur.fetchall()

    return render_template("reservation_form.html", errors=errors, selected=selected,
                           member_options=member_options, book_options=book_options)


@bp.route("/reservations/<int:reservation_id>/cancel", methods=["POST"])
def cancel_reservation(reservation_id):
    check_csrf()
    with get_cursor() as cur:
        cur.execute("UPDATE reservations SET status = 'cancelled' "
                    "WHERE reservation_id = %s AND status = 'pending' RETURNING book_id", (reservation_id,))
        row = cur.fetchone()
        if row:
            release_unneeded_holds(cur, row["book_id"])      # a held copy may go back on the shelf
        else:
            cur.execute("SELECT 1 FROM reservations WHERE reservation_id = %s", (reservation_id,))
            if not cur.fetchone():
                abort(404)
    flash("Reservation cancelled." if row else "That reservation is not waiting any more.",
          "success" if row else "warning")
    return redirect(safe_next(request.form.get("next")) or url_for("reservations.list_reservations"))
