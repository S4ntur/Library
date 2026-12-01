"""Members: the list, adding, one member's page, editing, suspending, deleting."""
import re
from decimal import Decimal

import psycopg2
from flask import Blueprint, abort, flash, redirect, render_template, request, url_for

import config
from db import escape_like, get_cursor, paginate
from queries import FINES_FROM, FINES_SELECT, LOANS_FROM, LOANS_SELECT, MEMBERS_SQL
from security import check_csrf, safe_next

bp = Blueprint("members", __name__)

MEMBER_STATUSES = ("active", "suspended")        # the only values the database allows
MEMBER_FIELDS = ("first_name", "last_name", "email", "phone")
MEMBER_LIMITS = {"first_name": 100, "last_name": 100, "email": 150, "phone": 30}
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
PHONE_RE = re.compile(r"^[0-9+\-\s()]{5,30}$")


def validate_member(form):
    """Check the form. Returns a dict {field: error message}; an empty dict means it is valid."""
    errors = {}
    if not form["first_name"]:
        errors["first_name"] = "First name is required."
    if not form["last_name"]:
        errors["last_name"] = "Last name is required."
    if not form["email"]:
        errors["email"] = "Email is required."
    elif not EMAIL_RE.match(form["email"]):
        errors["email"] = "Enter a valid email address."
    if form["phone"] and not PHONE_RE.match(form["phone"]):
        errors["phone"] = "Use digits, spaces, + - ( ) only (5-30 characters)."
    for field, limit in MEMBER_LIMITS.items():
        if len(form[field]) > limit and field not in errors:
            errors[field] = f"Must be {limit} characters or fewer."
    return errors


# ---------------------------------------------------------------- the list
@bp.route("/members")
def list_members():
    search_query = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "")
    page = request.args.get("page", 1, type=int)

    conditions, params = [], []
    if search_query:
        like = f"%{escape_like(search_query)}%"
        conditions.append("(m.first_name ILIKE %s OR m.last_name ILIKE %s OR m.email ILIKE %s "
                          "OR (m.first_name || ' ' || m.last_name) ILIKE %s)")
        params.extend([like] * 4)
    if status_filter:
        conditions.append("m.status = %s")
        params.append(status_filter)
    where_sql = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    with get_cursor(read_only=True) as cur:
        members_data, total_members, page, pages = paginate(
            cur,
            inner_sql=f"{MEMBERS_SQL} {where_sql} GROUP BY m.member_id",
            params=params,
            order_sql="last_name, first_name, member_id",
            page=page,
            per_page=config.MEMBERS_PER_PAGE,
        )
    return render_template(
        "members.html", members=members_data, statuses=list(MEMBER_STATUSES),
        search_query=search_query, status_filter=status_filter, total_members=total_members,
        page=page, pages=pages,
        query_args={k: v for k, v in request.args.items() if k != "page" and v},
    )


# ---------------------------------------------------------------- add
@bp.route("/members/new", methods=["GET", "POST"])
def new_member():
    form = {field: "" for field in MEMBER_FIELDS}
    errors = {}

    if request.method == "POST":
        check_csrf()
        form = {field: request.form.get(field, "").strip() for field in MEMBER_FIELDS}
        errors = validate_member(form)

        if not errors:
            try:
                with get_cursor() as cur:
                    cur.execute("SELECT 1 FROM members WHERE lower(email) = lower(%s)", (form["email"],))
                    if cur.fetchone():
                        errors["email"] = "A member with this email already exists."
                    else:
                        cur.execute(
                            "INSERT INTO members (first_name, last_name, email, phone, membership_date, status) "
                            "VALUES (%s, %s, %s, %s, CURRENT_DATE, 'active')",
                            (form["first_name"], form["last_name"], form["email"], form["phone"] or None),
                        )
            except psycopg2.errors.UniqueViolation:       # two people saved the same email at once
                errors["email"] = "A member with this email already exists."
            if not errors:
                flash(f"Member {form['first_name']} {form['last_name']} was added.", "success")
                return redirect(url_for("members.list_members"))

    return render_template("member_form.html", form=form, errors=errors, limits=MEMBER_LIMITS, editing=None)


# ---------------------------------------------------------------- one member
@bp.route("/members/<int:member_id>")
def show_member(member_id):
    with get_cursor(read_only=True) as cur:
        cur.execute(
            "SELECT member_id, first_name, last_name, email, phone, status, "
            "TO_CHAR(membership_date, 'Mon DD, YYYY') AS joined_label, "
            "(SELECT COUNT(*) FROM loans WHERE member_id = m.member_id) AS loans_n, "
            "(SELECT COUNT(*) FROM reservations WHERE member_id = m.member_id) AS reservations_n "
            "FROM members m WHERE member_id = %s", (member_id,))
        member = cur.fetchone()
        if not member:
            abort(404)

        cur.execute(f"{LOANS_SELECT} {LOANS_FROM} WHERE m.member_id = %s "
                    "ORDER BY (l.return_date IS NULL) DESC, l.loan_date DESC, l.loan_id DESC LIMIT 50",
                    (member_id,))
        loans_data = cur.fetchall()

        cur.execute(f"{FINES_SELECT} {FINES_FROM} WHERE m.member_id = %s "
                    "ORDER BY (f.status = 'unpaid') DESC, f.issued_date DESC, f.fine_id DESC", (member_id,))
        fines_data = cur.fetchall()

        cur.execute(
            "SELECT r.reservation_id, r.status, b.title, TO_CHAR(r.reservation_date, 'Mon DD, YYYY') AS date_label "
            "FROM reservations r JOIN books b ON b.book_id = r.book_id WHERE r.member_id = %s "
            "ORDER BY (r.status = 'pending') DESC, r.reservation_date DESC, r.reservation_id DESC LIMIT 20",
            (member_id,))
        reservations_data = cur.fetchall()

    unpaid_total = sum((f["amount"] for f in fines_data if f["status"] == "unpaid"), Decimal("0"))
    return render_template(
        "member_detail.html", member=member, loans=loans_data, fines=fines_data,
        reservations=reservations_data,
        active_count=sum(1 for loan in loans_data if not loan["is_returned"]),
        unpaid_total=unpaid_total,
        can_delete=(member["loans_n"] == 0 and member["reservations_n"] == 0),
        current_url=url_for("members.show_member", member_id=member_id),
    )


# ---------------------------------------------------------------- edit
@bp.route("/members/<int:member_id>/edit", methods=["GET", "POST"])
def edit_member(member_id):
    with get_cursor(read_only=True) as cur:
        cur.execute("SELECT member_id, first_name, last_name, email, phone FROM members "
                    "WHERE member_id = %s", (member_id,))
        member = cur.fetchone()
    if not member:
        abort(404)

    form = {field: (member[field] or "") for field in MEMBER_FIELDS}
    errors = {}

    if request.method == "POST":
        check_csrf()
        form = {field: request.form.get(field, "").strip() for field in MEMBER_FIELDS}
        errors = validate_member(form)

        if not errors:
            try:
                with get_cursor() as cur:
                    cur.execute("SELECT 1 FROM members WHERE lower(email) = lower(%s) AND member_id <> %s",
                                (form["email"], member_id))
                    if cur.fetchone():
                        errors["email"] = "Another member already uses this email."
                    else:
                        cur.execute(
                            "UPDATE members SET first_name = %s, last_name = %s, email = %s, phone = %s "
                            "WHERE member_id = %s",
                            (form["first_name"], form["last_name"], form["email"],
                             form["phone"] or None, member_id))
            except psycopg2.errors.UniqueViolation:
                errors["email"] = "Another member already uses this email."
            if not errors:
                flash("Member details were saved.", "success")
                return redirect(url_for("members.show_member", member_id=member_id))

    return render_template("member_form.html", form=form, errors=errors, limits=MEMBER_LIMITS, editing=member)


# ---------------------------------------------------------------- suspend / reactivate
def change_status(member_id, new_status, done_message):
    check_csrf()
    with get_cursor() as cur:
        cur.execute("SELECT first_name, last_name, status FROM members WHERE member_id = %s FOR UPDATE",
                    (member_id,))
        member = cur.fetchone()
        if not member:
            abort(404)
        changed = member["status"] != new_status
        if changed:
            cur.execute("UPDATE members SET status = %s WHERE member_id = %s", (new_status, member_id))
    name = f"{member['first_name']} {member['last_name']}"
    flash(done_message.format(name=name) if changed else f"{name} is already {new_status}.",
          "success" if changed else "warning")
    return redirect(safe_next(request.form.get("next"))
                    or url_for("members.show_member", member_id=member_id))


@bp.route("/members/<int:member_id>/suspend", methods=["POST"])
def suspend_member(member_id):
    return change_status(member_id, "suspended",
                         "{name} was suspended and can't borrow books until reactivated.")


@bp.route("/members/<int:member_id>/reactivate", methods=["POST"])
def reactivate_member(member_id):
    return change_status(member_id, "active", "{name} is active again.")


# ---------------------------------------------------------------- pay all fines / delete
@bp.route("/members/<int:member_id>/fines/pay", methods=["POST"])
def pay_all_fines(member_id):
    check_csrf()
    with get_cursor() as cur:
        cur.execute("SELECT 1 FROM members WHERE member_id = %s", (member_id,))
        if not cur.fetchone():
            abort(404)
        cur.execute(
            "UPDATE fines SET status = 'paid', paid_date = CURRENT_DATE "
            "WHERE status = 'unpaid' AND loan_id IN (SELECT loan_id FROM loans WHERE member_id = %s) "
            "RETURNING amount", (member_id,))
        paid = cur.fetchall()
    if paid:
        total = sum((row["amount"] for row in paid), Decimal("0"))
        flash(f"{len(paid)} fine(s) totalling ${total:.2f} were marked as paid.", "success")
    else:
        flash("This member has no unpaid fines.", "warning")
    return redirect(url_for("members.show_member", member_id=member_id))


@bp.route("/members/<int:member_id>/delete", methods=["POST"])
def delete_member(member_id):
    """Only a member with NO history can be deleted. Everyone else should be suspended."""
    check_csrf()
    deleted = False
    with get_cursor() as cur:
        cur.execute("SELECT first_name, last_name FROM members WHERE member_id = %s FOR UPDATE", (member_id,))
        member = cur.fetchone()
        if not member:
            abort(404)
        cur.execute("SELECT (SELECT COUNT(*) FROM loans WHERE member_id = %s) AS loans_n, "
                    "(SELECT COUNT(*) FROM reservations WHERE member_id = %s) AS reservations_n",
                    (member_id, member_id))
        history = cur.fetchone()
        if history["loans_n"] == 0 and history["reservations_n"] == 0:
            cur.execute("DELETE FROM members WHERE member_id = %s", (member_id,))
            deleted = True
    name = f"{member['first_name']} {member['last_name']}"
    if deleted:
        flash(f"{name} was deleted.", "success")
        return redirect(url_for("members.list_members"))
    flash(f"{name} has loan or reservation history and can't be deleted. Suspend them instead.", "warning")
    return redirect(url_for("members.show_member", member_id=member_id))
