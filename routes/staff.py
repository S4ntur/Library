"""Staff accounts: see who has an account, and remove one. (Adding is done on the register page.)"""
from flask import Blueprint, flash, redirect, render_template, session, url_for

from db import get_cursor
from security import check_csrf

bp = Blueprint("staff", __name__)


@bp.route("/staff")
def list_staff():
    with get_cursor(read_only=True) as cur:
        cur.execute("SELECT staff_id, login, TO_CHAR(created_at, 'Mon DD, YYYY') AS created_label "
                    "FROM staff ORDER BY login")
        accounts = cur.fetchall()
    return render_template("staff.html", accounts=accounts, my_id=session.get("staff_id"))


@bp.route("/staff/<int:staff_id>/delete", methods=["POST"])
def delete_staff(staff_id):
    check_csrf()
    if staff_id == session.get("staff_id"):
        flash("You can't delete the account you are logged in with.", "warning")
        return redirect(url_for("staff.list_staff"))
    with get_cursor() as cur:
        cur.execute("SELECT COUNT(*) AS n FROM staff")
        if cur.fetchone()["n"] <= 1:
            flash("The last staff account can't be deleted.", "warning")
            return redirect(url_for("staff.list_staff"))
        cur.execute("DELETE FROM staff WHERE staff_id = %s RETURNING login", (staff_id,))
        deleted = cur.fetchone()
    flash(f'Account "{deleted["login"]}" was deleted.' if deleted else "That account no longer exists.",
          "success" if deleted else "warning")
    return redirect(url_for("staff.list_staff"))
