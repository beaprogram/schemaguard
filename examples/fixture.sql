CREATE TABLE loans(id INTEGER PRIMARY KEY, user_code TEXT NOT NULL, legacy_state TEXT NOT NULL);
INSERT INTO loans VALUES(1, 'A17', 'issued'), (2, 'B21', 'returned'), (3, 'C04', 'issued');
