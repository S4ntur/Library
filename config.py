

import os
from decimal import Decimal

from dotenv import load_dotenv

load_dotenv()   # copies the lines of the .env file into os.environ


def get_env(name, default=None):
    """Read one setting. With no default, a missing setting stops the app with a clear message."""
    value = os.environ.get(name, default)
    if value is None or value == "":
        raise RuntimeError(f"Missing setting {name}. Copy .env.example to .env and fill it in.")
    return value


def optional_env(name, default=""):
    """Like get_env, but the setting may be missing."""
    return os.environ.get(name, default)


# ---- Library rules (change these numbers to change the policy) ----
LOAN_DAYS = 14                          # how long a book can be kept
MAX_ACTIVE_LOANS = 5                    # books one member can hold at once
MAX_UNPAID_FINES = Decimal("10.00")     # at or above this, a member can't borrow
FINE_PER_DAY = Decimal("0.50")          # late fine per day (0 turns fines off)

# ---- How many rows each list page shows ----
BOOKS_PER_PAGE = 24
MEMBERS_PER_PAGE = 50
LOANS_PER_PAGE = 50
FINES_PER_PAGE = 50
RESERVATIONS_PER_PAGE = 50
