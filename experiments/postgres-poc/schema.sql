-- Deliberately separate experimental schema, never run on Nagora's database.
BEGIN;
CREATE ROLE nagora_poc_app NOLOGIN NOSUPERUSER NOBYPASSRLS;
CREATE SCHEMA poc;
CREATE TABLE poc.tenant(id bigint PRIMARY KEY);
CREATE TABLE poc.movement(
  owner bigint NOT NULL REFERENCES poc.tenant,
  id bigint NOT NULL,
  amount bigint NOT NULL CHECK(amount BETWEEN 1 AND 9999999999999),
  PRIMARY KEY(owner,id)
);
CREATE TABLE poc.request(
  owner bigint NOT NULL, key text NOT NULL, movement bigint NOT NULL,
  amount bigint NOT NULL CHECK(amount BETWEEN 1 AND 9999999999999), paid_on date NOT NULL,
  PRIMARY KEY(owner,key), UNIQUE(owner,key,movement,amount,paid_on),
  FOREIGN KEY(owner,movement) REFERENCES poc.movement(owner,id)
);
CREATE TABLE poc.settlement(
  owner bigint NOT NULL, key text NOT NULL, movement bigint NOT NULL,
  amount bigint NOT NULL CHECK(amount BETWEEN 1 AND 9999999999999), paid_on date NOT NULL,
  PRIMARY KEY(owner,key),
  FOREIGN KEY(owner,movement) REFERENCES poc.movement(owner,id),
  FOREIGN KEY(owner,key,movement,amount,paid_on) REFERENCES poc.request(owner,key,movement,amount,paid_on)
);
CREATE TABLE poc.audit(
  owner bigint NOT NULL, key text NOT NULL, event text NOT NULL,
  PRIMARY KEY(owner,key), FOREIGN KEY(owner,key) REFERENCES poc.settlement(owner,key)
);
-- The trusted application sets transaction-local tenant context, never user SQL.
-- This is defense in depth, not authentication or a grant of arbitrary DB access.
DO $$ DECLARE tbl text; BEGIN
  FOREACH tbl IN ARRAY ARRAY['movement','request','settlement','audit'] LOOP
    EXECUTE format('ALTER TABLE poc.%I ENABLE ROW LEVEL SECURITY',tbl);
    EXECUTE format($policy$CREATE POLICY tenant_scope ON poc.%I TO nagora_poc_app USING (owner = NULLIF(current_setting('nagora.owner',true),'')::bigint) WITH CHECK (owner = NULLIF(current_setting('nagora.owner',true),'')::bigint)$policy$,tbl);
  END LOOP;
END $$;
GRANT USAGE ON SCHEMA poc TO nagora_poc_app;
GRANT SELECT ON poc.movement,poc.request,poc.settlement,poc.audit TO nagora_poc_app;
GRANT UPDATE(amount) ON poc.movement TO nagora_poc_app; -- row lock needs UPDATE privilege
GRANT INSERT ON poc.request,poc.settlement,poc.audit TO nagora_poc_app;

CREATE FUNCTION poc.record_payment(p_owner bigint,p_movement bigint,p_key text,p_amount bigint,p_day date)
RETURNS text LANGUAGE plpgsql SECURITY INVOKER SET search_path TO pg_catalog,poc AS $$
DECLARE capacity bigint; paid numeric; previous record;
BEGIN
  IF p_amount IS NULL OR p_amount < 1 OR p_amount > 9999999999999 OR p_day IS NULL THEN
    RAISE EXCEPTION 'invalid cents/date' USING ERRCODE='23514';
  END IF;
  SELECT amount INTO capacity FROM poc.movement
    WHERE owner=p_owner AND id=p_movement FOR UPDATE;
  IF NOT FOUND THEN RAISE EXCEPTION 'movement absent' USING ERRCODE='P0002'; END IF;
  INSERT INTO poc.request VALUES(p_owner,p_key,p_movement,p_amount,p_day)
    ON CONFLICT(owner,key) DO NOTHING;
  IF NOT FOUND THEN
    SELECT movement,amount,paid_on INTO previous FROM poc.request WHERE owner=p_owner AND key=p_key;
    IF NOT FOUND OR ROW(previous.movement,previous.amount,previous.paid_on) IS DISTINCT FROM ROW(p_movement,p_amount,p_day) THEN
      RAISE EXCEPTION 'request conflict' USING ERRCODE='23514';
    END IF;
    RETURN 'replay';
  END IF;
  SELECT COALESCE(sum(amount),0) INTO paid FROM poc.settlement WHERE owner=p_owner AND movement=p_movement;
  IF paid + p_amount > capacity THEN RAISE EXCEPTION 'over capacity' USING ERRCODE='23514'; END IF;
  INSERT INTO poc.settlement VALUES(p_owner,p_key,p_movement,p_amount,p_day);
  INSERT INTO poc.audit VALUES(p_owner,p_key,'payment');
  RETURN 'inserted';
END $$;
REVOKE ALL ON FUNCTION poc.record_payment(bigint,bigint,text,bigint,date) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION poc.record_payment(bigint,bigint,text,bigint,date) TO nagora_poc_app;

INSERT INTO poc.tenant VALUES(1),(2);
INSERT INTO poc.movement VALUES
 (1,100,1100000),(1,200,10000),(1,300,10000),(1,400,10000),
 (1,500,10001),(1,600,9999999999999),(2,100,1000),(2,999,1000);
COMMIT;
