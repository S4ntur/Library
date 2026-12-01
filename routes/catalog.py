"""The public catalog: the first page everybody sees. Search by title or author, filter, sort."""
import time

from flask import Blueprint, render_template, request

import config
from db import escape_like, get_cursor, paginate
from queries import BOOK_DATA_SQL

bp = Blueprint("catalog", __name__)

# Only keys of this dictionary ever reach the SQL text, never what the user typed.
BOOK_SORTS = {
    "title_asc": "title ASC",
    "title_desc": "title DESC",
    "year_desc": "publication_year DESC NULLS LAST, title ASC",
    "year_asc": "publication_year ASC NULLS LAST, title ASC",
}
DEFAULT_SORT = "title_asc"

_categories = {"at": 0.0, "names": []}


def get_categories(cur):
    """Category names almost never change, so they are remembered for 5 minutes."""
    if not _categories["names"] or time.time() - _categories["at"] > 300:
        cur.execute("SELECT category_name FROM categories ORDER BY category_name")
        _categories["names"] = [row["category_name"] for row in cur.fetchall()]
        _categories["at"] = time.time()
    return _categories["names"]


@bp.route("/")
def index():
    # 1. Read what the user asked for (the part of the web address after the "?")
    search_query = request.args.get("q", "").strip()
    category_filter = request.args.get("category", "")
    availability_filter = request.args.get("availability", "")
    sort_by = request.args.get("sort", DEFAULT_SORT)
    if sort_by not in BOOK_SORTS:
        sort_by = DEFAULT_SORT
    page = request.args.get("page", 1, type=int)

    # 2. Build the WHERE part. The values go in `params`, never into the SQL text
    #    (that is what makes the page safe from SQL injection).
    conditions, params = [], []
    if search_query:
        like = f"%{escape_like(search_query)}%"
        conditions.append("(title ILIKE %s OR COALESCE(authors_list, '') ILIKE %s)")
        params.extend([like, like])
    if category_filter:
        conditions.append("category_name = %s")
        params.append(category_filter)
    if availability_filter == "available":
        conditions.append("available_copies > 0")
    elif availability_filter == "unavailable":
        conditions.append("available_copies = 0")
    where_sql = ("WHERE " + " AND ".join(conditions)) if conditions else ""

    # 3. Ask the database
    with get_cursor(read_only=True) as cur:
        categories = get_categories(cur)
        books, total_books, page, pages = paginate(
            cur,
            inner_sql=f"SELECT * FROM ({BOOK_DATA_SQL}) AS bd {where_sql}",
            params=params,
            order_sql=f"{BOOK_SORTS[sort_by]}, book_id",
            page=page,
            per_page=config.BOOKS_PER_PAGE,
        )

    # 4. Hand the data to the template, which builds the HTML
    return render_template(
        "index.html",
        books=books,
        categories=categories,
        search_query=search_query,
        category_filter=category_filter,
        availability_filter=availability_filter,
        sort_by=sort_by,
        has_filters=bool(search_query or category_filter or availability_filter or sort_by != DEFAULT_SORT),
        total_books=total_books,
        page=page,
        pages=pages,
        query_args={k: v for k, v in request.args.items() if k != "page" and v},  # keeps filters in the page links
    )
