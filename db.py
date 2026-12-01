import logging
import threading
import time
from contextlib import contextmanager
from math import ceil

import psycopg2
from psycopg2.extras import RealDictCursor
from psycopg2.pool import ThreadedConnectionPool

import config

logger = logging.getLogger(__name__)

POOL_SIZE = 10
IDLE_PING_SECONDS = 120  

_pool = None
_pool_lock = threading.Lock()
_last_used = {}          


def _get_pool():
    """Create the pool the first time it is needed."""
    global _pool
    with _pool_lock:
        if _pool is None:
            started = time.perf_counter()
            _pool = ThreadedConnectionPool(
                1,
                POOL_SIZE,
                host=config.get_env("DB_HOST"),
                port=config.get_env("DB_PORT", "5432"),
                dbname=config.get_env("DB_NAME", "postgres"),
                user=config.get_env("DB_USER"),
                password=config.get_env("DB_PASSWORD"),
            )
            logger.info("Opened database connection in %.2fs", time.perf_counter() - started)
        return _pool


def _is_alive(conn):
    """A connection that sat unused for a while may have been closed by the server."""
    last = _last_used.get(id(conn))
    if last is None or time.time() - last < IDLE_PING_SECONDS:
        return True
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT 1")
        conn.rollback()
        return True
    except (psycopg2.OperationalError, psycopg2.InterfaceError):
        return False


def _borrow_connection(pool):
    for _ in range(3):
        conn = pool.getconn()
        if not conn.closed and _is_alive(conn):
            return conn
        _last_used.pop(id(conn), None)
        pool.putconn(conn, close=True)       
    raise psycopg2.OperationalError("Could not get a working database connection.")


@contextmanager
def get_cursor(read_only=False):
    pool = _get_pool()
    conn = _borrow_connection(pool)
    broken = False
    try:
        conn.autocommit = read_only
        with conn.cursor(cursor_factory=RealDictCursor) as cur:
            yield cur
        if not read_only:
            conn.commit()
    except Exception as error:
        if isinstance(error, (psycopg2.OperationalError, psycopg2.InterfaceError)):
            broken = True               
        else:
            try:
                conn.rollback()
            except Exception:
                broken = True
        raise
    finally:
        if not broken and not conn.closed:
            try:
                conn.autocommit = False
            except Exception:
                broken = True
        if broken or conn.closed:
            _last_used.pop(id(conn), None)
            pool.putconn(conn, close=True)
        else:
            _last_used[id(conn)] = time.time()
            pool.putconn(conn)


def paginate(cur, inner_sql, params, order_sql, page, per_page, extra_sql=""):

    sql = (
        f"SELECT t.*, COUNT(*) OVER() AS total_rows{extra_sql} "
        f"FROM ({inner_sql}) AS t ORDER BY {order_sql} LIMIT %s OFFSET %s"
    )
    page = max(page, 1)
    cur.execute(sql, list(params) + [per_page, (page - 1) * per_page])
    rows = cur.fetchall()
    if not rows and page > 1:        
        page = 1
        cur.execute(sql, list(params) + [per_page, 0])
        rows = cur.fetchall()
    total = rows[0]["total_rows"] if rows else 0
    pages = max(ceil(total / per_page), 1)
    return rows, total, min(page, pages), pages


def escape_like(text):
    return text.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
