-- 000_schema.sql: the library tables, created from scratch.
-- Only needed for a NEW empty database (for example on your own computer).
-- Your Supabase database already has these tables: skip this file there.

CREATE TABLE IF NOT EXISTS categories (
    category_id   serial PRIMARY KEY,
    category_name varchar(100) NOT NULL UNIQUE
);

CREATE TABLE IF NOT EXISTS authors (
    author_id  serial PRIMARY KEY,
    first_name varchar(100) NOT NULL,
    last_name  varchar(100) NOT NULL
);

CREATE TABLE IF NOT EXISTS books (
    book_id          serial PRIMARY KEY,
    isbn             varchar(17) NOT NULL UNIQUE,
    title            varchar(255) NOT NULL,
    category_id      integer REFERENCES categories(category_id),
    publication_year integer CHECK (publication_year BETWEEN 1500 AND EXTRACT(YEAR FROM CURRENT_DATE)),
    description      text,
    cover_image_key  text
);

CREATE TABLE IF NOT EXISTS book_authors (
    book_id   integer NOT NULL REFERENCES books(book_id),
    author_id integer NOT NULL REFERENCES authors(author_id),
    PRIMARY KEY (book_id, author_id)
);

CREATE TABLE IF NOT EXISTS book_copies (
    copy_id        serial PRIMARY KEY,
    book_id        integer NOT NULL REFERENCES books(book_id),
    inventory_code varchar(30) NOT NULL UNIQUE,
    status         varchar(20) NOT NULL DEFAULT 'available'
                   CHECK (status IN ('available', 'loaned', 'reserved', 'lost')),
    location_shelf varchar(50)
);

CREATE TABLE IF NOT EXISTS members (
    member_id       serial PRIMARY KEY,
    first_name      varchar(100) NOT NULL,
    last_name       varchar(100) NOT NULL,
    email           varchar(255) NOT NULL UNIQUE,
    phone           varchar(30),
    membership_date date NOT NULL DEFAULT CURRENT_DATE,
    status          varchar(20) NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended'))
);

CREATE TABLE IF NOT EXISTS loans (
    loan_id     serial PRIMARY KEY,
    copy_id     integer NOT NULL REFERENCES book_copies(copy_id),
    member_id   integer NOT NULL REFERENCES members(member_id),
    loan_date   date NOT NULL DEFAULT CURRENT_DATE,
    due_date    date NOT NULL,
    return_date date,
    CHECK (due_date >= loan_date),
    CHECK (return_date IS NULL OR return_date >= loan_date)
);

CREATE TABLE IF NOT EXISTS fines (
    fine_id     serial PRIMARY KEY,
    loan_id     integer NOT NULL REFERENCES loans(loan_id),
    amount      numeric(8,2) NOT NULL CHECK (amount >= 0),
    issued_date date NOT NULL DEFAULT CURRENT_DATE,
    paid_date   date,
    status      varchar(20) NOT NULL DEFAULT 'unpaid' CHECK (status IN ('unpaid', 'paid', 'waived'))
);

CREATE TABLE IF NOT EXISTS reservations (
    reservation_id   serial PRIMARY KEY,
    book_id          integer NOT NULL REFERENCES books(book_id),
    member_id        integer NOT NULL REFERENCES members(member_id),
    reservation_date date NOT NULL DEFAULT CURRENT_DATE,
    status           varchar(20) NOT NULL DEFAULT 'pending'
                     CHECK (status IN ('pending', 'fulfilled', 'expired', 'cancelled'))
);
