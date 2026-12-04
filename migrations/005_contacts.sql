BEGIN;

CREATE TABLE IF NOT EXISTS administrative_contact (
    id INTEGER PRIMARY KEY,
    owner INTEGER NOT NULL REFERENCES account(id),
    name TEXT CHECK(name IS NULL OR length(trim(name)) BETWEEN 1 AND 120),
    contact TEXT CHECK(contact IS NULL OR length(trim(contact)) BETWEEN 1 AND 160),
    archived INTEGER NOT NULL DEFAULT 0 CHECK(archived IN (0,1)),
    CHECK(name IS NOT NULL OR contact IS NOT NULL),
    UNIQUE(owner,id)
);
CREATE INDEX IF NOT EXISTS administrative_contact_owner_active
    ON administrative_contact(owner,archived,id);

CREATE TABLE IF NOT EXISTS administrative_contact_movement (
    owner INTEGER NOT NULL,
    contact_id INTEGER NOT NULL,
    movement_id INTEGER NOT NULL,
    PRIMARY KEY(owner,movement_id),
    FOREIGN KEY(owner,contact_id) REFERENCES administrative_contact(owner,id),
    FOREIGN KEY(owner,movement_id) REFERENCES movement(owner,id)
);
CREATE INDEX IF NOT EXISTS administrative_contact_movement_contact
    ON administrative_contact_movement(owner,contact_id);

CREATE TRIGGER IF NOT EXISTS administrative_contact_movement_income
BEFORE INSERT ON administrative_contact_movement
WHEN NOT EXISTS (
    SELECT 1 FROM movement
    WHERE owner=NEW.owner AND id=NEW.movement_id AND kind='income'
)
BEGIN SELECT RAISE(ABORT,'Only income movements can be linked'); END;

CREATE TRIGGER IF NOT EXISTS administrative_contact_movement_income_update
BEFORE UPDATE ON administrative_contact_movement
WHEN NOT EXISTS (
    SELECT 1 FROM movement
    WHERE owner=NEW.owner AND id=NEW.movement_id AND kind='income'
)
BEGIN SELECT RAISE(ABORT,'Only income movements can be linked'); END;

COMMIT;
