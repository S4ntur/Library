"""
START HERE.

This file creates the web application, plugs in the pages (one file per topic in routes/),
and runs the checks that apply to every request:
  * every page except the public ones needs a staff login,
  * how long each page took is logged,
  * friendly error pages.

Run it with:   python app.py
"""
import logging
import os
import time
from datetime import timedelta

import psycopg2
from flask import Flask, flash, g, jsonify, redirect, render_template, request, session, url_for

import config
import search_engine
import security
import storage
from routes import (
    auth, books, catalog, dashboard, find, fines, loans, members, reservations, staff, voice,
)

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = Flask(__name__)
app.secret_key = config.get_env("SECRET_KEY")          # signs the login cookie
app.permanent_session_lifetime = timedelta(hours=8)    # a login lasts 8 hours
app.config.update(
    MAX_CONTENT_LENGTH=2 * 1024 * 1024,                # no request may be bigger than 2 MB
    SESSION_COOKIE_HTTPONLY=True,                      # JavaScript can't read the login cookie
    SESSION_COOKIE_SAMESITE="Lax",                     # not sent with other sites' form posts
    SESSION_COOKIE_SECURE=config.optional_env("COOKIE_SECURE") == "1",   # set to 1 on HTTPS
)

# Each file in routes/ holds the pages of one topic (a "blueprint").
for module in (auth, books, catalog, dashboard, find, fines, loans, members,
               reservations, staff, voice):
    app.register_blueprint(module.bp)

# Things every template can use
app.jinja_env.globals["csrf_token"] = security.csrf_token
app.template_filter("cover_url")(storage.cover_url)


@app.context_processor
def add_current_user():
    """`current_user` is the login of the staff member who is logged in (or None)."""
    return {"current_user": session.get("login")}


# ---- checks that run before / after every request ----
# These pages work without logging in. EVERYTHING else needs a login ("secure by default").
PUBLIC_PAGES = {
    "catalog.index", "find.find_books", "auth.login", "auth.register", "voice.transcribe", "static",
}


@app.before_request
def start_timer():
    g.started = time.perf_counter()


@app.before_request
def require_login():
    if request.endpoint is None or request.endpoint in PUBLIC_PAGES:
        return None
    if "staff_id" in session:
        return None
    if request.method == "GET":
        return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
    flash("Please log in first.", "warning")
    return redirect(url_for("auth.login"))


@app.after_request
def log_time(response):
    if request.endpoint != "static" and hasattr(g, "started"):
        logger.info("%s %s -> %s in %.2fs", request.method, request.path,
                    response.status_code, time.perf_counter() - g.started)
    return response


# ---- friendly error pages ----
@app.errorhandler(psycopg2.Error)
def database_error(error):
    logger.exception("Database error")
    return render_template("error.html", title="Database error",
                           message="We couldn't reach the database. Please try again in a moment."), 500


@app.errorhandler(400)
def bad_request(error):
    return render_template("error.html", title="Invalid request",
                           message="The form expired or was not valid. Go back, reload the page, and try again."), 400


@app.errorhandler(404)
def not_found(error):
    return render_template("error.html", title="Page not found", message="That page doesn't exist."), 404


@app.errorhandler(413)
def too_large(error):
    if request.path == "/transcribe":
        return jsonify(error="The recording is too long."), 413
    return render_template("error.html", title="Upload too big", message="That upload is too big."), 413


if __name__ == "__main__":
    search_engine.warm_up()          # start loading the search model in the background
    # Debug mode (automatic reload, detailed errors) only when FLASK_DEBUG=1 in .env
    app.run(debug=os.environ.get("FLASK_DEBUG") == "1")