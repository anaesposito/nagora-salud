-- Read-only verification repeated before replacement, after replacement and restore.
DO $$ BEGIN
  IF (SELECT count(*) FROM poc.request) <> 6 OR (SELECT count(*) FROM poc.settlement) <> 6 OR (SELECT count(*) FROM poc.audit) <> 6 THEN
    RAISE EXCEPTION 'wrong row count'; END IF;
  IF (SELECT sum(amount) FROM poc.settlement WHERE owner=1 AND movement=100) <> 250000 THEN RAISE EXCEPTION 'wrong caja'; END IF;
  IF (SELECT amount FROM poc.movement WHERE owner=1 AND id=100) - (SELECT sum(amount) FROM poc.settlement WHERE owner=1 AND movement=100) <> 850000 THEN RAISE EXCEPTION 'wrong pendiente'; END IF;
  IF (SELECT count(*) FROM poc.settlement WHERE owner=1 AND movement=200) <> 1 OR (SELECT sum(amount) FROM poc.settlement WHERE owner=1 AND movement=200) <> 7000 THEN RAISE EXCEPTION 'concurrent overcapacity'; END IF;
  IF (SELECT count(*) FROM poc.settlement WHERE owner=1 AND movement=300) <> 1 OR (SELECT sum(amount) FROM poc.settlement WHERE owner=1 AND movement=300) <> 1234 THEN RAISE EXCEPTION 'concurrent replay'; END IF;
  IF EXISTS(SELECT 1 FROM poc.request WHERE key IN ('rollback','over','too-big','wrong-owner','wrong-fk','wrong-policy')) THEN RAISE EXCEPTION 'invalid request remained'; END IF;
  IF (SELECT amount FROM poc.settlement WHERE owner=1 AND key='cents') <> 10001 OR (SELECT amount FROM poc.settlement WHERE owner=1 AND key='max') <> 9999999999999 THEN RAISE EXCEPTION 'precision'; END IF;
  IF (SELECT amount FROM poc.settlement WHERE owner=2 AND key='partial') <> 33 THEN RAISE EXCEPTION 'owner collision'; END IF;
END $$;
BEGIN;
SET LOCAL ROLE nagora_poc_app;
DO $$ BEGIN
  IF EXISTS(SELECT 1 FROM poc.movement) THEN RAISE EXCEPTION 'no context should deny'; END IF;
END $$;
SET LOCAL nagora.owner='2';
DO $$ BEGIN
  IF (SELECT count(*) FROM poc.movement) <> 2 OR (SELECT count(*) FROM poc.settlement) <> 1 OR EXISTS(SELECT 1 FROM poc.audit WHERE owner=1) THEN RAISE EXCEPTION 'tenant scope'; END IF;
END $$;
ROLLBACK;
SELECT 'PASS exact states and tenant policy';
