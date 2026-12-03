ALTER TABLE loans ADD COLUMN status TEXT NOT NULL DEFAULT 'active' CHECK(status IN ('active','closed'));
UPDATE loans SET status = 'closed' WHERE legacy_state = 'returned';
CREATE INDEX loans_status ON loans(status);
