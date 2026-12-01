-- 001_staff.sql: accounts for people who may use the staff pages.
-- Run once in the Supabase SQL Editor.
-- Only a HASH of the password is stored, never the password itself.

CREATE TABLE IF NOT EXISTS staff (
    staff_id      serial PRIMARY KEY,
    login         varchar(40) NOT NULL UNIQUE,
    password_hash text        NOT NULL,
    created_at    timestamptz NOT NULL DEFAULT now()
);

-- Block access through Supabase's public API. The Flask app connects directly
-- as the database owner, so it is not affected.
ALTER TABLE staff ENABLE ROW LEVEL SECURITY;
