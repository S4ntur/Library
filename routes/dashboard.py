"""The staff home page: the library's numbers at a glance."""
from flask import Blueprint, render_template

from db import get_cursor
from queries import LOANS_FROM, LOANS_SELECT

bp = Blueprint("dashboard", __name__)


@bp.route("/dashboard")
def home():
    with get_cursor(read_only=True) as cur:
        # One query, many small sub-queries: one network trip for all the numbers.
        cur.execute("""
            SELECT
                (SELECT COUNT(*) FROM books) AS books_n,
                (SELECT COUNT(*) FROM book_copies) AS copies_n,
                (SELECT COUNT(*) FROM book_copies WHERE status = 'available') AS available_n,
                (SELECT COUNT(*) FROM loans WHERE return_date IS NULL) AS active_loans_n,
                (SELECT COUNT(*) FROM loans WHERE return_date IS NULL AND due_date < CURRENT_DATE) AS overdue_n,
                (SELECT COUNT(*) FROM members WHERE status = 'active') AS members_n,
                (SELECT COUNT(*) FROM members WHERE status = 'suspended') AS suspended_n,
                (SELECT COUNT(*) FROM fines WHERE status = 'unpaid') AS unpaid_n,
                (SELECT COALESCE(SUM(amount), 0) FROM fines WHERE status = 'unpaid') AS unpaid_total,
                (SELECT COUNT(*) FROM reservations WHERE status = 'pending') AS waiting_n
        """)
        stats = cur.fetchone()

        # The five loans that are most overdue
        cur.execute(
            f"{LOANS_SELECT} {LOANS_FROM} "
            "WHERE l.return_date IS NULL AND l.due_date < CURRENT_DATE "
            "ORDER BY l.due_date, l.loan_id LIMIT 5"
        )
        overdue_loans = cur.fetchall()

    return render_template("dashboard.html", stats=stats, overdue_loans=overdue_loans)
