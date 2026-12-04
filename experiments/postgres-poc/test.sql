BEGIN;
SET LOCAL ROLE nagora_poc_app;
SET LOCAL nagora.owner='1';
DO $$ BEGIN
  IF poc.record_payment(1,100,'partial',250000,'2026-12-04') <> 'inserted' THEN RAISE EXCEPTION 'initial payment'; END IF;
  IF poc.record_payment(1,100,'partial',250000,'2026-12-04') <> 'replay' THEN RAISE EXCEPTION 'idempotence'; END IF;
  IF (SELECT sum(amount) FROM poc.settlement WHERE movement=100) <> 250000 THEN RAISE EXCEPTION 'wrong caja'; END IF;
  IF (SELECT amount FROM poc.movement WHERE id=100) - (SELECT sum(amount) FROM poc.settlement WHERE movement=100) <> 850000 THEN RAISE EXCEPTION 'wrong pendiente'; END IF;
  BEGIN
    PERFORM poc.record_payment(1,100,'partial',250001,'2026-12-04');
    RAISE EXCEPTION 'key payload conflict accepted';
  EXCEPTION WHEN check_violation THEN NULL; END;
  BEGIN
    PERFORM poc.record_payment(1,100,'over',850001,'2026-12-04');
    RAISE EXCEPTION 'overpayment accepted';
  EXCEPTION WHEN check_violation THEN NULL; END;
  IF EXISTS(SELECT 1 FROM poc.request WHERE key='over') THEN RAISE EXCEPTION 'failed request persisted'; END IF;
  IF poc.record_payment(1,500,'cents',10001,'2026-12-04') <> 'inserted' THEN RAISE EXCEPTION 'cent payment'; END IF;
  IF poc.record_payment(1,600,'max',9999999999999,'2026-12-04') <> 'inserted' THEN RAISE EXCEPTION 'max payment'; END IF;
  BEGIN
    PERFORM poc.record_payment(1,600,'too-big',10000000000000,'2026-12-04');
    RAISE EXCEPTION 'over max accepted';
  EXCEPTION WHEN check_violation THEN NULL; END;
  IF EXISTS(SELECT 1 FROM poc.movement WHERE owner=2) THEN RAISE EXCEPTION 'cross read'; END IF;
  BEGIN
    PERFORM poc.record_payment(2,999,'wrong-owner',1,'2026-12-04');
    RAISE EXCEPTION 'cross function accepted';
  EXCEPTION WHEN no_data_found THEN NULL; END;
  BEGIN
    INSERT INTO poc.request VALUES(1,'wrong-fk',999,1,'2026-12-04');
    RAISE EXCEPTION 'cross FK accepted';
  EXCEPTION WHEN foreign_key_violation THEN NULL; END;
  BEGIN
    INSERT INTO poc.request VALUES(2,'wrong-policy',999,1,'2026-12-04');
    RAISE EXCEPTION 'cross write accepted';
  EXCEPTION WHEN insufficient_privilege THEN NULL; END;
  BEGIN
    UPDATE poc.settlement SET amount=2 WHERE key='partial';
    RAISE EXCEPTION 'ledger update accepted';
  EXCEPTION WHEN insufficient_privilege THEN NULL; END;
END $$;
COMMIT;
BEGIN;
SET LOCAL ROLE nagora_poc_app;
SET LOCAL nagora.owner='2';
SELECT poc.record_payment(2,100,'partial',33,'2026-12-04');
COMMIT;
BEGIN;
SET LOCAL ROLE nagora_poc_app;
SET LOCAL nagora.owner='1';
SELECT poc.record_payment(1,400,'rollback',1234,'2026-12-04');
ROLLBACK;
SELECT 'PASS sequential cents, rollback, tenant constraints, idempotence';
