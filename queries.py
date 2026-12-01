
BOOK_DATA_SQL = """
    SELECT
        b.book_id,
        b.title,
        b.isbn,
        b.publication_year,
        b.description,
        b.cover_image_key,
        COALESCE(c.category_name, 'Uncategorized') AS category_name,
        (
            SELECT string_agg(
                       concat_ws(' ', a.first_name, a.last_name),
                       ', ' ORDER BY a.last_name, a.first_name
                   )
            FROM book_authors ba
            JOIN authors a ON a.author_id = ba.author_id
            WHERE ba.book_id = b.book_id
        ) AS authors_list,
        (
            SELECT COUNT(*) FROM book_copies bc
            WHERE bc.book_id = b.book_id AND bc.status = 'available'
        ) AS available_copies,
        (
            SELECT COUNT(*) FROM book_copies bc
            WHERE bc.book_id = b.book_id
        ) AS total_copies
    FROM books b
    LEFT JOIN categories c ON c.category_id = b.category_id
"""


# Loans: one row per loan, with readable dates and "how many days overdue".
LOANS_SELECT = """
    SELECT
        l.loan_id,
        l.loan_date,
        l.due_date,
        l.return_date,
        b.title,
        bc.inventory_code,
        m.member_id,
        m.first_name,
        m.last_name,
        TO_CHAR(l.loan_date, 'Mon DD, YYYY') AS loan_label,
        TO_CHAR(l.due_date, 'Mon DD, YYYY') AS due_label,
        TO_CHAR(l.return_date, 'Mon DD, YYYY') AS return_label,
        (l.return_date IS NOT NULL) AS is_returned,
        CASE WHEN l.return_date IS NULL AND l.due_date < CURRENT_DATE
             THEN CURRENT_DATE - l.due_date ELSE 0 END AS days_overdue
"""
LOANS_FROM = """
    FROM loans l
    JOIN book_copies bc ON bc.copy_id = l.copy_id
    JOIN books b ON b.book_id = bc.book_id
    JOIN members m ON m.member_id = l.member_id
"""


# Fines: one row per fine with the book and the member it belongs to.
FINES_SELECT = """
    SELECT f.fine_id, f.amount, f.status, f.issued_date,
           TO_CHAR(f.issued_date, 'Mon DD, YYYY') AS issued_label,
           TO_CHAR(f.paid_date, 'Mon DD, YYYY') AS paid_label,
           b.title, m.member_id, m.first_name, m.last_name
"""
FINES_FROM = """
    FROM fines f
    JOIN loans l ON l.loan_id = f.loan_id
    JOIN book_copies bc ON bc.copy_id = l.copy_id
    JOIN books b ON b.book_id = bc.book_id
    JOIN members m ON m.member_id = l.member_id
"""


# Members, with how many books they have out and how much they owe.
# (GROUP BY member_id is added by the page that uses it.)
MEMBERS_SQL = """
    SELECT
        m.member_id,
        m.first_name,
        m.last_name,
        m.email,
        m.phone,
        m.status,
        TO_CHAR(m.membership_date, 'Mon DD, YYYY') AS joined_date,
        COUNT(DISTINCT l.loan_id) FILTER (WHERE l.return_date IS NULL) AS active_loans,
        COALESCE(SUM(f.amount) FILTER (WHERE f.status = 'unpaid'), 0) AS unpaid_fines
    FROM members m
    LEFT JOIN loans l ON l.member_id = m.member_id
    LEFT JOIN fines f ON f.loan_id = l.loan_id
"""
