

def _waiting_and_held(cur, book_id):
    cur.execute(
        "SELECT "
        "(SELECT COUNT(*) FROM reservations WHERE book_id = %s AND status = 'pending') AS waiting, "
        "(SELECT COUNT(*) FROM book_copies WHERE book_id = %s AND status = 'reserved') AS held",
        (book_id, book_id),
    )
    row = cur.fetchone()
    return row["waiting"], row["held"]


def copy_status_after_return(cur, book_id):
    """Status for a copy that was just returned: 'reserved' if somebody is waiting, else 'available'."""
    waiting, held = _waiting_and_held(cur, book_id)
    return "reserved" if waiting > held else "available"


def release_unneeded_holds(cur, book_id):
    """Put held copies back on the shelf when fewer people are waiting than copies are held."""
    waiting, held = _waiting_and_held(cur, book_id)
    extra = held - waiting
    if extra > 0:
        cur.execute(
            "UPDATE book_copies SET status = 'available' WHERE copy_id IN ("
            "SELECT copy_id FROM book_copies WHERE book_id = %s AND status = 'reserved' "
            "ORDER BY copy_id DESC LIMIT %s)",
            (book_id, extra),
        )
