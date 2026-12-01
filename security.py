"""
Small security helpers used by many pages.

* CSRF token: a secret code stored in the user's session and put in every form. A POST without
  the right code (for example from a malicious website) is refused.
* normalize_spoken: speech recognition can't be trusted with capitals or spaces, so logins and
  passwords are compared with only lowercase letters and digits.
* safe_next: only allow redirects to pages of THIS site.
* hit counters: remember how often something happened recently (to stop too many login tries).
"""
import secrets
import time

from flask import abort, request, session


def csrf_token():
    """The session's token (created the first time it is asked for)."""
    if "csrf" not in session:
        session["csrf"] = secrets.token_hex(16)
    return session["csrf"]


def csrf_valid():
    """True if the request carries this session's token (a form field, or a header from JavaScript)."""
    sent = (request.form.get("csrf_token") or request.headers.get("X-CSRF-Token", "")).encode()
    expected = session.get("csrf", "").encode()
    return bool(expected) and secrets.compare_digest(sent, expected)


def check_csrf():
    """Stop with error 400 unless the request carries the right token."""
    if not csrf_valid():
        abort(400)


def normalize_spoken(text):
    """'Blue  Tiger, Moon!' -> 'bluetigermoon' (only lowercase letters and digits are kept)."""
    return "".join(ch for ch in (text or "").lower() if ch.isalnum())


def safe_next(target):
    """Return `target` only if it is a path on this site (blocks links to other websites)."""
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return None


def client_ip():
    return request.remote_addr or "unknown"


# ---- remembering recent events (kept in memory; reset when the app restarts) ----
_hits = {}


def count_hit(bucket, ip, window_seconds):
    """Record one event for this ip and return how many happened in the last `window_seconds`."""
    now = time.time()
    recent = [t for t in _hits.get((bucket, ip), []) if now - t < window_seconds]
    recent.append(now)
    _hits[(bucket, ip)] = recent
    return len(recent)


def recent_hits(bucket, ip, window_seconds):
    """How many events happened in the last `window_seconds` (without recording a new one)."""
    now = time.time()
    return len([t for t in _hits.get((bucket, ip), []) if now - t < window_seconds])


def clear_hits(bucket, ip):
    _hits.pop((bucket, ip), None)
