
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

import config
from db import escape_like, get_cursor, paginate
from queries import FINES_FROM, FINES_SELECT
from security import check_csrf, safe_next

bp = Blueprint("fines", __name__)

# Only keys of this dictionary reach the SQL text, never what the user typed.
FINE_FILTERS = {
    "unpaid": "f.status = 'unpaid'",
    "paid": "f.status = 'paid'",
    "waived": "f.status = 'waived'",
    "all": "TRUE",
}


@bp.route("/fines")
def list_fines():
    status = request.args.get("status", "unpaid")
    if status not in FINE_FILTERS:
        status = "unpaid"
    search_query = request.args.get("q", "").strip()
    page = request.args.get("page", 1, type=int)

    conditions, params = [FINE_FILTERS[status]], []
    if search_query:
        like = f"%{escape_like(search_query)}%"
        conditions.append("(b.title ILIKE %s OR m.first_name ILIKE %s OR m.last_name ILIKE %s "
                          "OR (m.first_name || ' ' || m.last_name) ILIKE %s)")
        params.extend([like] * 4)
    where_sql = "WHERE " + " AND ".join(conditions)

    totals_sql = ("SELECT COUNT(*) FILTER (WHERE status = 'unpaid') AS unpaid_n, "
                  "COALESCE(SUM(amount) FILTER (WHERE status = 'unpaid'), 0) AS unpaid_total FROM fines")
    with get_cursor(read_only=True) as cur:
        # The totals for the page header ride along as extra columns: one network trip in total.
        fines_data, total_fines, page, pages = paginate(
            cur,
            inner_sql=f"{FINES_SELECT} {FINES_FROM} {where_sql}",
            params=params,
            order_sql="issued_date DESC, fine_id DESC",
            page=page,
            per_page=config.FINES_PER_PAGE,
            extra_sql=(", (SELECT COUNT(*) FROM fines WHERE status = 'unpaid') AS unpaid_n"
                       ", (SELECT COALESCE(SUM(amount), 0) FROM fines WHERE status = 'unpaid') AS unpaid_total"),
        )
        if fines_data:
            totals = fines_data[0]
        else:                                   # no rows on this page: ask for the totals separately
            cur.execute(totals_sql)
            totals = cur.fetchone()

    return render_template(
        "fines.html", fines=fines_data, status=status, search_query=search_query,
        tabs=[("unpaid", "Unpaid", totals["unpaid_n"]), ("paid", "Paid", None),
              ("waived", "Waived", None), ("all", "All", None)],
        q_arg={"q": search_query} if search_query else {},
        unpaid_total=totals["unpaid_total"], total_fines=total_fines, page=page, pages=pages,
        current_url=request.full_path.rstrip("?"),
        query_args={k: v for k, v in request.args.items() if k != "page" and v},
    )


def settle_fine(fine_id, new_status, verb):
    """Move one UNPAID fine to 'paid' or 'waived'. A settled fine can't be changed again."""
    check_csrf()
    with get_cursor() as cur:
        cur.execute(
            "UPDATE fines SET status = %s, "
            "paid_date = CASE WHEN %s = 'paid' THEN CURRENT_DATE ELSE NULL END "
            "WHERE fine_id = %s AND status = 'unpaid' RETURNING amount",
            (new_status, new_status, fine_id))
        row = cur.fetchone()
        if not row:
            cur.execute("SELECT 1 FROM fines WHERE fine_id = %s", (fine_id,))
            if not cur.fetchone():
                abort(404)
    if row:
        flash(f"Fine of ${row['amount']:.2f} was {verb}.", "success")
    else:
        flash("That fine was already settled.", "warning")
    return redirect(safe_next(request.form.get("next")) or url_for("fines.list_fines"))


@bp.route("/fines/<int:fine_id>/pay", methods=["POST"])
def pay_fine(fine_id):
    return settle_fine(fine_id, "paid", "marked as paid")


@bp.route("/fines/<int:fine_id>/waive", methods=["POST"])
def waive_fine(fine_id):
    return settle_fine(fine_id, "waived", "waived")
