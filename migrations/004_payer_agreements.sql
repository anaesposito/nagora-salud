BEGIN;
CREATE TABLE IF NOT EXISTS payer_agreement(
 id INTEGER PRIMARY KEY, owner INTEGER NOT NULL, payer INTEGER NOT NULL,
 valid_from TEXT NOT NULL, valid_until TEXT, days INTEGER NOT NULL CHECK(typeof(days)='integer' AND days BETWEEN 0 AND 730),
 discount_basis_points INTEGER CHECK(discount_basis_points IS NULL OR (typeof(discount_basis_points)='integer' AND discount_basis_points BETWEEN 0 AND 10000)),
 discount_fixed_cents INTEGER CHECK(discount_fixed_cents IS NULL OR (typeof(discount_fixed_cents)='integer' AND discount_fixed_cents BETWEEN 0 AND 9999999999999)),
 CHECK(valid_until IS NULL OR valid_until>=valid_from),
 FOREIGN KEY(owner,payer) REFERENCES payer(owner,id),
 UNIQUE(owner,id)
);
CREATE INDEX IF NOT EXISTS payer_agreement_period ON payer_agreement(owner,payer,valid_from,valid_until);
CREATE TRIGGER IF NOT EXISTS payer_agreement_overlap_insert BEFORE INSERT ON payer_agreement
WHEN EXISTS(SELECT 1 FROM payer_agreement a WHERE a.owner=NEW.owner AND a.payer=NEW.payer
 AND a.valid_from<=COALESCE(NEW.valid_until,'9999-12-31') AND NEW.valid_from<=COALESCE(a.valid_until,'9999-12-31'))
BEGIN SELECT RAISE(ABORT,'Payer agreement period overlap'); END;
CREATE TRIGGER IF NOT EXISTS payer_agreement_overlap_update BEFORE UPDATE ON payer_agreement
WHEN EXISTS(SELECT 1 FROM payer_agreement a WHERE a.id<>OLD.id AND a.owner=NEW.owner AND a.payer=NEW.payer
 AND a.valid_from<=COALESCE(NEW.valid_until,'9999-12-31') AND NEW.valid_from<=COALESCE(a.valid_until,'9999-12-31'))
BEGIN SELECT RAISE(ABORT,'Payer agreement period overlap'); END;
CREATE TABLE IF NOT EXISTS payer_agreement_request(
 owner INTEGER NOT NULL, key TEXT NOT NULL, agreement INTEGER NOT NULL, fingerprint TEXT NOT NULL,
 PRIMARY KEY(owner,key), FOREIGN KEY(owner,key) REFERENCES request(owner,key),
 FOREIGN KEY(owner,agreement) REFERENCES payer_agreement(owner,id)
);
COMMIT;
