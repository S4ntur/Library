-- =====================================================================
-- seed.sql: wipe and refill the library database with clean sample data
--
-- !! THIS DELETES ALL EXISTING DATA in the 9 library tables. !!
-- Make sure you ran the books_backup / *_backup CREATE TABLE statements first.
--
-- How to run (DataGrip):
--   1. Use the Supabase connection on port 5432 (not 6543).
--   2. Set the Tx dropdown to "Manual" so nothing is permanent yet.
--   3. Run the whole script (Ctrl+Enter on the selected text, or run as script).
--   4. Look at the check queries at the bottom.
--   5. If everything looks right, run:  COMMIT;     otherwise:  ROLLBACK;
--
-- Everything is linked by NAME (category names, book titles, member emails),
-- never by typed ID numbers, so IDs can't get mixed up again.
-- =====================================================================

BEGIN;

-- Columns added for covers and descriptions (safe to run if they already exist)
ALTER TABLE books
    ADD COLUMN IF NOT EXISTS description text,
    ADD COLUMN IF NOT EXISTS cover_image_key text;

-- ---------------------------------------------------------------------
-- 1. Wipe everything and restart ID counters from 1
-- ---------------------------------------------------------------------
TRUNCATE TABLE fines, loans, reservations, book_copies, book_authors,
               books, authors, categories, members
    RESTART IDENTITY CASCADE;

-- ---------------------------------------------------------------------
-- 2. Categories
-- ---------------------------------------------------------------------
INSERT INTO categories (category_name) VALUES
    ('Fantasy'),
    ('Science Fiction'),
    ('Classic Literature'),
    ('Computer Science'),
    ('History'),
    ('Mystery'),
    ('Science & Nature');

-- ---------------------------------------------------------------------
-- 3. Staging tables (exist only during this transaction)
-- ---------------------------------------------------------------------
CREATE TEMP TABLE seed_books (
    title    text,
    category text,
    year     int,
    descr    text
) ON COMMIT DROP;

INSERT INTO seed_books (title, category, year, descr) VALUES
    -- Fantasy
    ('Harry Potter and the Philosopher''s Stone', 'Fantasy', 1997, 'A young orphan learns he is a wizard and begins his first year at a school of magic.'),
    ('The Hobbit', 'Fantasy', 1937, 'A reluctant hobbit joins a band of dwarves on a quest to reclaim a treasure guarded by a dragon.'),
    ('The Fellowship of the Ring', 'Fantasy', 1954, 'A small group sets out to destroy a powerful ring and save Middle-earth from the Dark Lord.'),
    ('A Game of Thrones', 'Fantasy', 1996, 'Noble families scheme for the Iron Throne while an ancient threat gathers in the north.'),
    ('The Name of the Wind', 'Fantasy', 2007, 'A legendary wizard tells the story of his youth, from street orphan to famed arcanist.'),
    ('A Wizard of Earthsea', 'Fantasy', 1968, 'A gifted young mage''s pride unleashes a shadow he must hunt down across the archipelago.'),
    -- Science Fiction
    ('Dune', 'Science Fiction', 1965, 'On a desert planet that produces the most valuable substance in the universe, a noble family is betrayed and a young heir rises.'),
    ('Neuromancer', 'Science Fiction', 1984, 'A washed-up hacker is hired for one last job that pulls him into a dangerous artificial intelligence plot.'),
    ('Foundation', 'Science Fiction', 1951, 'A mathematician predicts the fall of a galactic empire and creates a plan to shorten the dark age that follows.'),
    ('The Left Hand of Darkness', 'Science Fiction', 1969, 'An envoy visits a planet whose people have no fixed gender and struggles to understand its politics and culture.'),
    ('Ender''s Game', 'Science Fiction', 1985, 'A gifted child is trained in a military school to lead humanity against an alien threat.'),
    ('The Martian', 'Science Fiction', 2011, 'An astronaut stranded on Mars must use science and ingenuity to survive until rescue.'),
    ('1984', 'Science Fiction', 1949, 'In a totalitarian state that watches everything, one man risks rebellion through a forbidden love and secret thoughts.'),
    -- Classic Literature
    ('Pride and Prejudice', 'Classic Literature', 1813, 'Elizabeth Bennet and Mr Darcy navigate pride, class, and first impressions in Regency England.'),
    ('Crime and Punishment', 'Classic Literature', 1866, 'A destitute student commits a murder and is consumed by guilt and a cat-and-mouse game with an investigator.'),
    ('To Kill a Mockingbird', 'Classic Literature', 1960, 'A young girl in the American South watches her lawyer father defend a man falsely accused of a crime.'),
    ('The Great Gatsby', 'Classic Literature', 1925, 'A mysterious millionaire throws lavish parties in pursuit of a lost love in 1920s New York.'),
    ('Moby-Dick', 'Classic Literature', 1851, 'Captain Ahab leads his crew on an obsessive hunt for the great white whale.'),
    ('War and Peace', 'Classic Literature', 1869, 'Five aristocratic families live through the Napoleonic invasion of Russia.'),
    -- Computer Science
    ('Introduction to Algorithms', 'Computer Science', 1990, 'A comprehensive textbook covering the design and analysis of core algorithms and data structures.'),
    ('Clean Code', 'Computer Science', 2008, 'A practical guide to writing readable, maintainable software.'),
    ('The Pragmatic Programmer', 'Computer Science', 1999, 'Tips and habits for becoming a more effective and adaptable software developer.'),
    ('Structure and Interpretation of Computer Programs', 'Computer Science', 1985, 'A classic computer science text that teaches programming ideas through the Scheme language.'),
    ('Designing Data-Intensive Applications', 'Computer Science', 2017, 'A deep look at the principles behind reliable, scalable, and maintainable data systems.'),
    ('The C Programming Language', 'Computer Science', 1978, 'The classic reference to the C language, written by its creators.'),
    ('Database System Concepts', 'Computer Science', 1986, 'A widely used textbook on database design, query languages, and transaction processing.'),
    ('Fluent Python', 'Computer Science', 2015, 'A guide to writing idiomatic Python by making full use of the language features.'),
    -- History
    ('Sapiens', 'History', 2011, 'A sweeping history of humankind from the Stone Age to the modern era.'),
    ('Guns, Germs, and Steel', 'History', 1997, 'An argument that geography and environment shaped the fortunes of human societies.'),
    ('The Silk Roads', 'History', 2015, 'A history of the world told through the trade routes connecting East and West.'),
    ('A People''s History of the United States', 'History', 1980, 'American history retold from the perspective of workers, minorities, and ordinary people.'),
    ('SPQR', 'History', 2015, 'A fresh history of ancient Rome from its origins up to the early third century.'),
    -- Mystery
    ('The Hound of the Baskervilles', 'Mystery', 1902, 'Sherlock Holmes investigates a family curse and a spectral hound on the moors.'),
    ('Murder on the Orient Express', 'Mystery', 1934, 'A famous detective must solve a murder among the passengers of a snowbound train.'),
    ('And Then There Were None', 'Mystery', 1939, 'Ten strangers on an island are killed one by one according to a nursery rhyme.'),
    ('The Girl with the Dragon Tattoo', 'Mystery', 2005, 'A journalist and a young hacker investigate a decades-old disappearance in a wealthy family.'),
    ('Gone Girl', 'Mystery', 2012, 'When a woman vanishes on her anniversary, suspicion falls on her husband.'),
    -- Science & Nature
    ('A Brief History of Time', 'Science & Nature', 1988, 'An accessible tour of black holes, the Big Bang, and the nature of time.'),
    ('Cosmos', 'Science & Nature', 1980, 'A journey through the universe and the place of humanity within it.'),
    ('The Selfish Gene', 'Science & Nature', 1976, 'A gene-centered view of evolution that popularized the idea of the meme.'),
    ('Thinking, Fast and Slow', 'Science & Nature', 2011, 'An exploration of the two systems of thought that drive human judgment and decisions.'),
    ('Silent Spring', 'Science & Nature', 1962, 'An investigation of the environmental harm caused by pesticides that helped launch the environmental movement.');

CREATE TEMP TABLE seed_authors (
    title      text,
    first_name text,
    last_name  text
) ON COMMIT DROP;

INSERT INTO seed_authors (title, first_name, last_name) VALUES
    ('Harry Potter and the Philosopher''s Stone', 'J.K.', 'Rowling'),
    ('The Hobbit', 'J.R.R.', 'Tolkien'),
    ('The Fellowship of the Ring', 'J.R.R.', 'Tolkien'),
    ('A Game of Thrones', 'George R.R.', 'Martin'),
    ('The Name of the Wind', 'Patrick', 'Rothfuss'),
    ('A Wizard of Earthsea', 'Ursula K.', 'Le Guin'),
    ('Dune', 'Frank', 'Herbert'),
    ('Neuromancer', 'William', 'Gibson'),
    ('Foundation', 'Isaac', 'Asimov'),
    ('The Left Hand of Darkness', 'Ursula K.', 'Le Guin'),
    ('Ender''s Game', 'Orson Scott', 'Card'),
    ('The Martian', 'Andy', 'Weir'),
    ('1984', 'George', 'Orwell'),
    ('Pride and Prejudice', 'Jane', 'Austen'),
    ('Crime and Punishment', 'Fyodor', 'Dostoevsky'),
    ('To Kill a Mockingbird', 'Harper', 'Lee'),
    ('The Great Gatsby', 'F. Scott', 'Fitzgerald'),
    ('Moby-Dick', 'Herman', 'Melville'),
    ('War and Peace', 'Leo', 'Tolstoy'),
    ('Introduction to Algorithms', 'Thomas H.', 'Cormen'),
    ('Introduction to Algorithms', 'Charles E.', 'Leiserson'),
    ('Introduction to Algorithms', 'Ronald L.', 'Rivest'),
    ('Introduction to Algorithms', 'Clifford', 'Stein'),
    ('Clean Code', 'Robert C.', 'Martin'),
    ('The Pragmatic Programmer', 'Andrew', 'Hunt'),
    ('The Pragmatic Programmer', 'David', 'Thomas'),
    ('Structure and Interpretation of Computer Programs', 'Harold', 'Abelson'),
    ('Structure and Interpretation of Computer Programs', 'Gerald Jay', 'Sussman'),
    ('Designing Data-Intensive Applications', 'Martin', 'Kleppmann'),
    ('The C Programming Language', 'Brian W.', 'Kernighan'),
    ('The C Programming Language', 'Dennis M.', 'Ritchie'),
    ('Database System Concepts', 'Abraham', 'Silberschatz'),
    ('Database System Concepts', 'Henry F.', 'Korth'),
    ('Database System Concepts', 'S.', 'Sudarshan'),
    ('Fluent Python', 'Luciano', 'Ramalho'),
    ('Sapiens', 'Yuval Noah', 'Harari'),
    ('Guns, Germs, and Steel', 'Jared', 'Diamond'),
    ('The Silk Roads', 'Peter', 'Frankopan'),
    ('A People''s History of the United States', 'Howard', 'Zinn'),
    ('SPQR', 'Mary', 'Beard'),
    ('The Hound of the Baskervilles', 'Arthur Conan', 'Doyle'),
    ('Murder on the Orient Express', 'Agatha', 'Christie'),
    ('And Then There Were None', 'Agatha', 'Christie'),
    ('The Girl with the Dragon Tattoo', 'Stieg', 'Larsson'),
    ('Gone Girl', 'Gillian', 'Flynn'),
    ('A Brief History of Time', 'Stephen', 'Hawking'),
    ('Cosmos', 'Carl', 'Sagan'),
    ('The Selfish Gene', 'Richard', 'Dawkins'),
    ('Thinking, Fast and Slow', 'Daniel', 'Kahneman'),
    ('Silent Spring', 'Rachel', 'Carson');

-- ---------------------------------------------------------------------
-- 4. Authors, books, and book-author links (matched by name)
-- ---------------------------------------------------------------------
INSERT INTO authors (first_name, last_name)
SELECT DISTINCT first_name, last_name FROM seed_authors;

-- NOTE: ISBNs below are PLACEHOLDERS (978 + running number), not real ISBNs.
INSERT INTO books (isbn, title, category_id, publication_year, description)
SELECT '978' || lpad((row_number() OVER (ORDER BY s.title))::text, 10, '0'),
       s.title,
       c.category_id,
       s.year,
       s.descr
FROM seed_books s
JOIN categories c ON c.category_name = s.category;

INSERT INTO book_authors (book_id, author_id)
SELECT b.book_id, a.author_id
FROM seed_authors s
JOIN books   b ON b.title = s.title
JOIN authors a ON a.first_name = s.first_name AND a.last_name = s.last_name;

-- ---------------------------------------------------------------------
-- 5. Physical copies: 1 to 3 per book, all 'available' for now
-- ---------------------------------------------------------------------
INSERT INTO book_copies (book_id, inventory_code, status, location_shelf)
SELECT b.book_id,
       'LIB-' || lpad(b.book_id::text, 4, '0') || '-' || n,
       'available',
       'Shelf ' || b.category_id
FROM books b
CROSS JOIN generate_series(1, 3) AS n
WHERE n <= 1 + (b.book_id % 3);

-- ---------------------------------------------------------------------
-- 6. Members (fake people, fake emails)
-- ---------------------------------------------------------------------
INSERT INTO members (first_name, last_name, email, phone, membership_date, status) VALUES
    ('Anna',    'Petrova',   'anna.petrova@example.com', '555-0101', DATE '2024-01-15', 'active'),
    ('Daniyar', 'Seitkali',  'daniyar.s@example.com',    '555-0102', DATE '2024-02-03', 'active'),
    ('Maria',   'Garcia',    'maria.garcia@example.com', '555-0103', DATE '2024-03-21', 'active'),
    ('John',    'Smith',     'john.smith@example.com',   '555-0104', DATE '2024-05-09', 'active'),
    ('Aigerim', 'Nurlanova', 'aigerim.n@example.com',    '555-0105', DATE '2024-06-30', 'active'),
    ('Liam',    'Johnson',   'liam.j@example.com',       '555-0106', DATE '2024-08-12', 'active'),
    ('Sofia',   'Rossi',     'sofia.rossi@example.com',  '555-0107', DATE '2024-09-25', 'active'),
    ('Omar',    'Hassan',    'omar.hassan@example.com',  '555-0108', DATE '2025-01-08', 'active'),
    ('Emily',   'Chen',      'emily.chen@example.com',   '555-0109', DATE '2025-02-17', 'active'),
    ('Arman',   'Bekov',     'arman.b@example.com',      '555-0110', DATE '2025-04-02', 'suspended'),
    ('Olga',    'Ivanova',   'olga.i@example.com',       '555-0111', DATE '2025-06-14', 'active'),
    ('Noah',    'Williams',  'noah.w@example.com',       '555-0112', DATE '2025-07-29', 'suspended');

-- ---------------------------------------------------------------------
-- 7. Loans (dates are relative to today; the first copy of each book is used)
--    Offsets are days from today. A NULL return offset means "still out".
-- ---------------------------------------------------------------------
INSERT INTO loans (copy_id, member_id, loan_date, due_date, return_date)
SELECT c.copy_id,
       m.member_id,
       CURRENT_DATE + v.loan_off,
       CURRENT_DATE + v.due_off,
       CURRENT_DATE + v.ret_off
FROM (VALUES
    ('Dune',          'anna.petrova@example.com', -10,   4, NULL::int),  -- on loan
    ('Clean Code',    'daniyar.s@example.com',    -20,  -6, NULL::int),  -- overdue
    ('The Hobbit',    'maria.garcia@example.com', -45, -31, -35),        -- returned early
    ('Sapiens',       'john.smith@example.com',    -5,   9, NULL::int),  -- on loan
    ('Gone Girl',     'aigerim.n@example.com',    -60, -46, -44),        -- returned late
    ('Neuromancer',   'liam.j@example.com',       -15,  -1, NULL::int),  -- overdue
    ('Cosmos',        'sofia.rossi@example.com',  -30, -16, -16),        -- returned on time
    ('The Martian',   'omar.hassan@example.com',   -8,   6, NULL::int)   -- on loan
) AS v(title, email, loan_off, due_off, ret_off)
JOIN books        b ON b.title = v.title
JOIN book_copies  c ON c.book_id = b.book_id AND c.inventory_code LIKE '%-1'
JOIN members      m ON m.email = v.email;

-- Copies that are currently out must not show as available
UPDATE book_copies
SET status = 'loaned'
WHERE copy_id IN (SELECT copy_id FROM loans WHERE return_date IS NULL);

-- ---------------------------------------------------------------------
-- 8. Fines (for late loans)
-- ---------------------------------------------------------------------
INSERT INTO fines (loan_id, amount, issued_date, paid_date, status)
SELECT l.loan_id,
       v.amount,
       CURRENT_DATE + v.issued_off,
       CASE WHEN v.status = 'paid' THEN CURRENT_DATE + v.issued_off + 1 END,
       v.status
FROM (VALUES
    ('The Hobbit', 2.00, -35, 'paid'),
    ('Gone Girl',  2.50, -44, 'unpaid'),
    ('Clean Code', 3.00,  -5, 'unpaid')
) AS v(title, amount, issued_off, status)
JOIN books       b ON b.title = v.title
JOIN book_copies c ON c.book_id = b.book_id
JOIN loans       l ON l.copy_id = c.copy_id;

-- ---------------------------------------------------------------------
-- 9. Reservations
-- ---------------------------------------------------------------------
INSERT INTO reservations (book_id, member_id, reservation_date, status)
SELECT b.book_id, m.member_id, CURRENT_DATE + v.day_off, 'pending'
FROM (VALUES
    ('Dune',       'john.smith@example.com', -2),
    ('Clean Code', 'emily.chen@example.com', -1),
    ('Sapiens',    'olga.i@example.com',     -3)
) AS v(title, email, day_off)
JOIN books   b ON b.title = v.title
JOIN members m ON m.email = v.email;

-- =====================================================================
-- CHECKS: review these results BEFORE committing
-- =====================================================================

-- Row counts (expect: 7 categories, 42 books, 12 members, 8 loans, 3 fines, 3 reservations)
SELECT 'categories' AS tbl, COUNT(*) FROM categories
UNION ALL SELECT 'authors',      COUNT(*) FROM authors
UNION ALL SELECT 'books',        COUNT(*) FROM books
UNION ALL SELECT 'book_authors', COUNT(*) FROM book_authors
UNION ALL SELECT 'book_copies',  COUNT(*) FROM book_copies
UNION ALL SELECT 'members',      COUNT(*) FROM members
UNION ALL SELECT 'loans',        COUNT(*) FROM loans
UNION ALL SELECT 'fines',        COUNT(*) FROM fines
UNION ALL SELECT 'reservations', COUNT(*) FROM reservations;

-- Spot check: every book with its category and authors
SELECT b.book_id, b.title, c.category_name,
       string_agg(concat_ws(' ', a.first_name, a.last_name), ', ') AS authors
FROM books b
JOIN categories c ON c.category_id = b.category_id
LEFT JOIN book_authors ba ON ba.book_id = b.book_id
LEFT JOIN authors a ON a.author_id = ba.author_id
GROUP BY b.book_id, b.title, c.category_name
ORDER BY b.book_id;

-- TEST MODE: the line below undoes everything, so nothing is changed.
-- Once the checks above look right, change ROLLBACK to COMMIT and run the script again.
ROLLBACK;
