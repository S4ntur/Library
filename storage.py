
import json
import logging
import re
import urllib.error
import urllib.request
from urllib.parse import quote, urlparse

import config

logger = logging.getLogger(__name__)
MAX_COVER_BYTES = 1_000_000


def _base_url():
    raw = config.optional_env("SUPABASE_URL").strip()
    parsed = urlparse(raw)
    # A postgresql:// connection string (which contains the DB password) must never be used here
    if parsed.scheme not in ("http", "https") or "@" in parsed.netloc:
        if raw:
            logger.warning("SUPABASE_URL is not a valid https://<project>.supabase.co address.")
        return None
    return f"{parsed.scheme}://{parsed.netloc}"


def _bucket():
    return config.optional_env("COVER_BUCKET", "book-covers")


def cover_url(key):
    """Public address of a cover image, or None when the book has no cover."""
    base = _base_url()
    if not key or not base:
        return None
    return f"{base}/storage/v1/object/public/{_bucket()}/{quote(key)}"


def can_upload():
    return bool(_base_url() and config.optional_env("SUPABASE_SERVICE_KEY"))


def slugify(text):
    """'Ender's Game' -> 'enders-game' (safe to use as a file name)."""
    text = re.sub(r"['\u2019,]", "", text.lower())
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-") or "book"


def detect_image(data):
    """Look at the first bytes of a file to see what it REALLY is. Returns (extension, mime) or None."""
    if data.startswith(b"\xff\xd8\xff"):
        return "jpg", "image/jpeg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png", "image/png"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "webp", "image/webp"
    return None


def upload_cover(file_name, data, mime):
    """Upload (or replace) one cover. Returns None on success, or an error message."""
    url = f"{_base_url()}/storage/v1/object/{_bucket()}/{quote(file_name)}"
    key = config.optional_env("SUPABASE_SERVICE_KEY")
    request = urllib.request.Request(
        url,
        data=data,
        method="POST",
        headers={
            "Authorization": f"Bearer {key}",
            "apikey": key,
            "Content-Type": mime,
            "x-upsert": "true",              # replace the file if it already exists
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=20):
            return None
    except urllib.error.HTTPError as error:
        try:
            detail = json.loads(error.read().decode("utf-8", "replace")).get("message", "")
        except Exception:
            detail = ""
        logger.warning("Cover upload refused (HTTP %s)", error.code)
        return f"Supabase refused the upload (error {error.code}). {detail}".strip()
    except Exception as error:
        logger.warning("Cover upload failed: %s", type(error).__name__)
        return "Could not reach Supabase Storage. Check SUPABASE_URL and your internet connection."
