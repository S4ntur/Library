-- 002_safety_rules.sql: rules the DATABASE itself enforces, even if the Python code has a bug.
-- Run once in the Supabase SQL Editor (safe to run twice).

-- 1. A physical copy can only be on loan to ONE person at a time.
CREATE UNIQUE INDEX IF NOT EXISTS one_active_loan_per_copy
    ON loans (copy_id) WHERE return_date IS NULL;

-- 2. A member can only wait once in the queue for the same book.
CREATE UNIQUE INDEX IF NOT EXISTS one_pending_reservation_per_member_book
    ON reservations (book_id, member_id) WHERE status = 'pending';

-- 3. One loan never gets two fines.
CREATE UNIQUE INDEX IF NOT EXISTS one_fine_per_loan ON fines (loan_id);

-- 4. Row Level Security: block Supabase's public API from reading or changing these tables.
--    The Flask app connects as the database owner, so it is not affected.
ALTER TABLE categories   ENABLE ROW LEVEL SECURITY;
ALTER TABLE authors      ENABLE ROW LEVEL SECURITY;
ALTER TABLE books        ENABLE ROW LEVEL SECURITY;
ALTER TABLE book_authors ENABLE ROW LEVEL SECURITY;
ALTER TABLE book_copies  ENABLE ROW LEVEL SECURITY;
ALTER TABLE members      ENABLE ROW LEVEL SECURITY;
ALTER TABLE loans        ENABLE ROW LEVEL SECURITY;
ALTER TABLE fines        ENABLE ROW LEVEL SECURITY;
ALTER TABLE reservations ENABLE ROW LEVEL SECURITY;
