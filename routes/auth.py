"""
Staff accounts: register, log in, log out.

* The password is NEVER stored. Only a "hash" is: a one-way scramble. To check a login, the typed
  password is scrambled the same way and compared with the stored hash.
* After a correct login the user's id is saved in the SESSION (a signed cookie in the browser).
  The check in app.py (require_login) looks for it on every page.
* The login and the password may be typed or spoken (voice is turned into text by routes/voice.py).
"""
import psycopg2
from flask import Blueprint, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

import config
from db import get_cursor
from security import (
    check_csrf, clear_hits, client_ip, count_hit, normalize_spoken, recent_hits, safe_next,
)

bp = Blueprint("auth", __name__)

MIN_LOGIN_LEN = 3
MAX_LOGIN_LEN = 40
MIN_PASSWORD_LEN = 10        # after normalizing: for example three or four words
MAX_FAILED_LOGINS = 5        # wrong tries allowed...
LOCKOUT_SECONDS = 600        # ...within this many seconds, then logins pause

# Checked when the login does not exist, so a wrong login takes as long as a wrong password
_DUMMY_HASH = generate_password_hash("not-a-real-password")


def registration_is_open(cur):
    """
    Anyone may create the FIRST account. After that only staff who are logged in can add more
    (otherwise anybody could register and the login would protect nothing).
    ALLOW_OPEN_REGISTRATION=1 in .env opens it for demos.
    """
    cur.execute("SELECT COUNT(*) AS n FROM staff")
    no_accounts_yet = cur.fetchone()["n"] == 0
    return (
        no_accounts_yet
        or "staff_id" in session
        or config.optional_env("ALLOW_OPEN_REGISTRATION") == "1"
    )


@bp.route("/login", methods=["GET", "POST"])
def login():
    if "staff_id" in session:
        return redirect(url_for("dashboard.home"))

    error = None
    next_url = safe_next(request.values.get("next"))

    if request.method == "POST":
        check_csrf()
        ip = client_ip()

        if recent_hits("failed-login", ip, LOCKOUT_SECONDS) >= MAX_FAILED_LOGINS:
            error = "Too many failed attempts. Please wait a few minutes and try again."
        else:
            name = normalize_spoken(request.form.get("login"))
            password = normalize_spoken(request.form.get("password"))

            with get_cursor(read_only=True) as cur:
                cur.execute("SELECT staff_id, login, password_hash FROM staff WHERE login = %s", (name,))
                user = cur.fetchone()

            password_ok = check_password_hash(user["password_hash"] if user else _DUMMY_HASH, password)

            if user and password_ok:
                clear_hits("failed-login", ip)
                session.clear()                  # start a fresh session after login
                session.permanent = True
                session["staff_id"] = user["staff_id"]
                session["login"] = user["login"]
                flash(f"Welcome, {user['login']}!", "success")
                return redirect(next_url or url_for("dashboard.home"))

            count_hit("failed-login", ip, LOCKOUT_SECONDS)
            error = "Login or password not recognised. Speak clearly and try again, or type them in."

    with get_cursor(read_only=True) as cur:
        can_register = registration_is_open(cur)
    return render_template("login.html", error=error, next_url=next_url, can_register=can_register)


@bp.route("/register", methods=["GET", "POST"])
def register():
    with get_cursor(read_only=True) as cur:
        allowed = registration_is_open(cur)
    if not allowed:
        flash("Registration is closed. Ask a staff member who is logged in to add you.", "warning")
        return redirect(url_for("auth.login"))

    errors = []
    if request.method == "POST":
        check_csrf()
        name = normalize_spoken(request.form.get("login"))
        password = normalize_spoken(request.form.get("password"))
        password_again = normalize_spoken(request.form.get("password2"))

        if not MIN_LOGIN_LEN <= len(name) <= MAX_LOGIN_LEN:
            errors.append(f"The login must be {MIN_LOGIN_LEN}-{MAX_LOGIN_LEN} letters or digits.")
        if len(password) < MIN_PASSWORD_LEN:
            errors.append(f"The password is too short. Use at least {MIN_PASSWORD_LEN} letters, "
                          "for example three or four words.")
        elif password == name:
            errors.append("The password must be different from the login.")
        if password != password_again:
            errors.append("The two passwords don't match. Say the same words both times.")

        if not errors:
            try:
                with get_cursor() as cur:
                    cur.execute("INSERT INTO staff (login, password_hash) VALUES (%s, %s)",
                                (name, generate_password_hash(password)))
            except psycopg2.errors.UniqueViolation:
                errors.append("That login is already taken. Choose another one.")

        if not errors:
            if "staff_id" in session:
                flash(f'Staff account "{name}" was created.', "success")
                return redirect(url_for("staff.list_staff"))
            flash("Account created. Now log in by saying your login and password.", "success")
            return redirect(url_for("auth.login"))

    return render_template("register.html", errors=errors, min_password_len=MIN_PASSWORD_LEN)


@bp.route("/logout", methods=["POST"])
def logout():
    check_csrf()
    session.clear()
    flash("You have been logged out.", "success")
    return redirect(url_for("catalog.index"))
