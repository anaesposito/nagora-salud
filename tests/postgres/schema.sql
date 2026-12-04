\set ON_ERROR_STOP on
BEGIN;
DO $$
DECLARE a bigint; b bigint; p bigint; m bigint; exp bigint; pay bigint; l bigint; con bigint; k bigint;
BEGIN
 IF (SELECT count(*) FROM information_schema.tables WHERE table_schema='public' AND table_type='BASE TABLE') <> 20 THEN
  RAISE EXCEPTION 'expected 20 tables';
 END IF;
 INSERT INTO account(email,name,secret) VALUES ('a@example.invalid','A','synthetic') RETURNING id INTO a;
 INSERT INTO account(email,name,secret) VALUES ('b@example.invalid','B','synthetic') RETURNING id INTO b;
 INSERT INTO recovery(owner,digest) VALUES(a,'synthetic');
 IF (SELECT expires FROM recovery WHERE owner=a) <> 0 THEN RAISE EXCEPTION 'recovery expires default'; END IF;
 UPDATE recovery SET expires=9999999999 WHERE owner=a;
 IF (SELECT expires FROM recovery WHERE owner=a) <> 9999999999 THEN RAISE EXCEPTION 'recovery expires epoch'; END IF;
 INSERT INTO payer(owner,name,kind,days,terms) VALUES(a,'Ficticio','insurance',30,'') RETURNING id INTO p;
 INSERT INTO movement(owner,kind,source,concept,amount,day,payer) VALUES(a,'income','insurance','Ficticio',1100000,'2026-12-04',p) RETURNING id INTO m;
 INSERT INTO movement(owner,kind,source,concept,amount,day) VALUES(a,'expense','expense','Ficticio gasto',1,'2026-12-04') RETURNING id INTO exp;
 INSERT INTO settlement(owner,movement,day,amount,reason) VALUES(a,m,'2026-12-04',250000,'cash') RETURNING id INTO pay;
 IF (SELECT amount FROM effective_settlement WHERE owner=a AND id=pay)<>250000 THEN RAISE EXCEPTION 'base view'; END IF;
 IF (SELECT amount FROM movement WHERE owner=a AND id=m) - (SELECT sum(amount) FROM effective_settlement WHERE owner=a AND movement=m) <> 850000 THEN RAISE EXCEPTION 'integer pending'; END IF;
 INSERT INTO request VALUES (a,'revision'),(a,'reverse'),(a,'liquidation1'),(a,'liquidation2');
 INSERT INTO payment_revision(owner,movement,payment,version,key,note,amount,day) VALUES(a,m,pay,1,'revision','adjust',250001,'2026-12-05');
 IF (SELECT amount FROM effective_settlement WHERE id=pay)<>250001 THEN RAISE EXCEPTION 'revision view'; END IF;
 INSERT INTO payment_revision(owner,movement,payment,version,key,note,amount,day) VALUES(a,m,pay,2,'reverse','reverse',NULL,NULL);
 IF EXISTS(SELECT FROM effective_settlement WHERE id=pay) THEN RAISE EXCEPTION 'reverse view'; END IF;
 BEGIN
  INSERT INTO settlement(owner,movement,day,amount,reason) VALUES(b,m,'2026-12-04',1,'cash');
  RAISE EXCEPTION 'cross-tenant settlement accepted';
 EXCEPTION WHEN foreign_key_violation THEN NULL; END;
 BEGIN
  UPDATE settlement SET amount=1 WHERE id=pay;
  RAISE EXCEPTION 'mutable settlement';
 EXCEPTION WHEN check_violation THEN NULL; END;
 BEGIN
  DELETE FROM payment_revision WHERE owner=a AND payment=pay;
  RAISE EXCEPTION 'mutable payment revision';
 EXCEPTION WHEN check_violation THEN NULL; END;
 INSERT INTO liquidation(owner,payer,reference) VALUES(a,p,'fake') RETURNING id INTO l;
 INSERT INTO liquidation_revision(owner,liquidation,version,key,fingerprint,day,received,method,note,payload) VALUES(a,l,1,'liquidation1','fp','2026-12-04',10001,'manual','','{}');
 INSERT INTO liquidation_allocation VALUES(a,l,1,m,10010,10010,10001,7,2,0,'discount','retention','');
 INSERT INTO settlement(owner,movement,day,amount,reason) VALUES(a,m,'2026-12-04',10001,'cash') RETURNING id INTO k;
 INSERT INTO liquidation_entry VALUES(a,l,1,m,k,'cash');
 IF (SELECT amount FROM effective_settlement WHERE id=k)<>10001 THEN RAISE EXCEPTION 'liquidation view'; END IF;
 INSERT INTO liquidation_revision(owner,liquidation,version,key,fingerprint,day,received,method,note,payload) VALUES(a,l,2,'liquidation2','fp2','2026-12-04',0,'manual','','{}');
 IF EXISTS(SELECT FROM effective_settlement WHERE id=k) THEN RAISE EXCEPTION 'obsolete liquidation view'; END IF;
 BEGIN
  INSERT INTO liquidation_allocation VALUES(a,l,2,m,100,100,98,0,0,0,'d','r','');
  RAISE EXCEPTION 'unbalanced allocation accepted';
 EXCEPTION WHEN check_violation THEN NULL; END;
 INSERT INTO payer_agreement(owner,payer,valid_from,valid_until,days) VALUES(a,p,'2026-01-01','2026-12-31',30);
 INSERT INTO payer_agreement(owner,payer,valid_from,valid_until,days) VALUES(a,p,'2027-01-01',NULL,30);
 BEGIN
  INSERT INTO payer_agreement(owner,payer,valid_from,valid_until,days) VALUES(a,p,'2026-12-31','2027-02-01',30);
  RAISE EXCEPTION 'overlap accepted';
 EXCEPTION WHEN exclusion_violation THEN NULL; END;
 INSERT INTO administrative_contact(owner,name) VALUES(a,'Ficticia') RETURNING id INTO con;
 INSERT INTO administrative_contact_movement VALUES(a,con,m);
 BEGIN
  INSERT INTO administrative_contact_movement VALUES(a,con,exp);
  RAISE EXCEPTION 'expense contact accepted';
 EXCEPTION WHEN check_violation THEN NULL; END;
 BEGIN
  INSERT INTO administrative_contact_movement VALUES(b,con,m);
  RAISE EXCEPTION 'cross-tenant contact accepted';
 EXCEPTION WHEN check_violation OR foreign_key_violation THEN NULL; END;
 INSERT INTO audit(owner,action,details) VALUES(a,'fake','synthetic');
 BEGIN
  DELETE FROM audit WHERE owner=a;
  RAISE EXCEPTION 'mutable audit';
 EXCEPTION WHEN check_violation THEN NULL; END;
 BEGIN
  INSERT INTO email_recovery VALUES(a,'bad',10,20);
  RAISE EXCEPTION 'invalid digest accepted';
 EXCEPTION WHEN check_violation THEN NULL; END;
 RAISE NOTICE 'PASS equivalent schema 20 tables, centavos, revisions, liquidation, tenant FK, agreement overlap, contact and immutable audit';
END;
$$;
ROLLBACK;
