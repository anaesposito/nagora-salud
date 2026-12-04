"""Fresh PostgreSQL QA proof only, separate lab schema, no provider or server."""
import os
import sqlite3
from contextlib import closing
from concurrent.futures import ThreadPoolExecutor

from email_recovery import EMAIL_LIFETIME, redeem_code, request_code
from postgres_qa_storage import Storage
from qa.recovery_dispatch import (
    LEASE_SECONDS, SyntheticMemoryTransport, acknowledge, cancel_owner,
    claim_one, clear_restored_dispatch, code_for, digest_code, dispatch_one,
    enqueue, install_test_schema, transaction)
from server import encode_password, valid_password
from test_email_recovery import MemoryTransport


class Lab:
    def __init__(self, dsn):
        self.storage = Storage(dsn)
        self.storage.initialize()
        with transaction(lambda:self.storage.connect(None)) as db:
            if db.execute('SELECT COUNT(*) FROM account').fetchone()[0] != 0:
                raise RuntimeError('Fresh synthetic QA database required')
            # No IF NOT EXISTS: never attach to an unknown existing lab schema.
            db.execute('CREATE SCHEMA nagora_dispatch_qa')
        with transaction(self.connect) as db:
            install_test_schema(db)

    def connect(self):
        db = self.storage.connect(None)
        # Fixed identifiers, never user input. Public account/email_recovery
        # retain #70 schema; the synthetic queue is confined to lab schema.
        try:
            db.execute('SET search_path TO nagora_dispatch_qa, public')
            return db
        except Exception:
            db.close()
            raise


def run(dsn):
    lab=Lab(dsn)
    connection=lab.connect
    keys={'test-v1':b'\xa5'*32}
    email='dispatch@example.test'
    original='fictional original password'
    new='fictional replacement password'
    now=1000
    mail=SyntheticMemoryTransport()

    with transaction(connection) as db:
        owner=db.execute('INSERT INTO account(email,name,secret,demo) VALUES(?,?,?,0)',
            (email,'Ficticia',encode_password(original))).lastrowid
        other=db.execute('INSERT INTO account(email,name,secret,demo) VALUES(?,?,?,0)',
            ('other@example.test','Otra',encode_password(original))).lastrowid
        db.execute('INSERT INTO account(email,name,secret,demo) VALUES(?,?,?,1)',
                   ('demo@example.test','Demo',''))
        db.execute('INSERT INTO session VALUES(?,?,?)',('owner-session',owner,99999))
        db.execute('INSERT INTO session VALUES(?,?,?)',('other-session',other,99999))

    def queue(recipient=email):
        with transaction(connection) as db:
            return enqueue(db,recipient,'test-v1',keys,now=now)

    def queued():
        with closing(connection()) as db:
            return [dict(row) for row in db.execute('SELECT * FROM qa_recovery_dispatch')]

    def active_digest():
        with closing(connection()) as db:
            row=db.execute('SELECT digest FROM email_recovery WHERE owner=?',(owner,)).fetchone()
            return row[0] if row else None

    def previous_token():
        transport=MemoryTransport()
        with transaction(connection) as db:
            request_code(db,email,transport,now=now-100)
        return transport.outbox[0][1]

    def poll(transport=mail, keyring=keys):
        return dispatch_one(connection,transport,keyring,clock=lambda:now)

    try:
        with transaction(connection) as db:
            db.execute("""INSERT INTO qa_recovery_dispatch(owner,job,key_id,digest,requested,expires,due)
                          VALUES(NULL,?,?,?,?,?,?)""", ('a'*64,'test-v1','b'*64,1000,1900,1000))
    except sqlite3.IntegrityError:
        pass
    else:
        raise AssertionError('NULL owner admitted')
    assert not queued()

    neutral=queue('unknown@example.test')
    assert neutral==queue('demo@example.test') and not queued()
    try:
        with transaction(connection) as db:
            assert enqueue(db,email,'test-v1',keys,now=now)==neutral
            raise RuntimeError('synthetic rollback')
    except RuntimeError as error:
        assert str(error)=='synthetic rollback'
    assert not queued()

    previous=previous_token()
    assert queue()==neutral
    item=queued()[0]
    code=code_for(item['job'],item['key_id'],keys)
    assert item['digest']==digest_code(code)
    assert item['expires']==now+EMAIL_LIFETIME
    assert code not in repr(item) and email not in repr(item) and keys['test-v1'].hex() not in repr(item)
    assert code not in repr(neutral)
    assert active_digest()==digest_code(previous)
    # The public marker must still accept the separate lab setup and reopening.
    lab.storage.initialize()
    assert queued()[0]['job']==item['job']
    print('PASS PostgreSQL dispatch: neutral response, mandatory owner, rollback, metadata-only persistence, public marker restart')

    class ProveUnlocked(SyntheticMemoryTransport):
        def send_code(self,*args,**kwargs):
            with closing(lab.storage.connect(None)) as db, db:
                # Fails immediately if the global app advisory lock was not released.
                db.execute("SET lock_timeout TO '250ms'")
                db.execute('BEGIN IMMEDIATE')
                db.execute('UPDATE account SET name=? WHERE id=?',('Updated',other))
                assert db.execute('SELECT digest FROM email_recovery WHERE owner=?',(owner,)).fetchone()[0]==digest_code(previous)
            super().send_code(*args,**kwargs)
    unlocked=ProveUnlocked()
    assert poll(unlocked)=='accepted'
    assert active_digest()==digest_code(code) and not queued()
    assert unlocked.messages[item['job']][1]==code
    print('PASS PostgreSQL dispatch: external simulated send outside write lock and promotes only after acceptance')

    now+=100
    queue()
    first=queued()[0]
    mail.fail=True
    assert poll()=='retry' and poll()=='idle'
    assert active_digest()==digest_code(code)
    now+=30
    queue()
    assert queued()[0]['job']==first['job']
    assert poll()=='retry'
    now+=60
    assert poll()=='discarded' and not queued()
    assert active_digest()==digest_code(code)
    mail.fail=False
    print('PASS PostgreSQL dispatch: bounded retries, old token preserved, no duplicate queued job')

    queue()
    with ThreadPoolExecutor(max_workers=2) as pool:
        claims=list(pool.map(lambda _:claim_one(connection,now=now),(1,2)))
    assert sum(c is not None for c in claims)==1
    claimed=next(c for c in claims if c)
    retry_code=code_for(claimed['job'],claimed['key_id'],keys)
    # Accepted before confirmation, followed by simulated crash.
    mail.send_code(email,retry_code,claimed['expires'],delivery_id=claimed['job'])
    assert poll()=='idle'
    now+=LEASE_SECONDS
    assert poll()=='accepted'
    assert mail.messages=={claimed['job']:(email,retry_code,claimed['expires'])}
    assert acknowledge(connection,claimed,accepted=True,now=now)=='stale'
    assert active_digest()==digest_code(retry_code)
    print('PASS PostgreSQL dispatch: parallel claims serialize and crash retry uses same code/id')

    now+=100
    queue()
    pending=claim_one(connection,now=now)
    with transaction(connection) as db:
        try:
            redeem_code(db,'other@example.test',retry_code,new,encode_password,now=now)
        except ValueError:
            pass
        else:
            raise AssertionError('cross-owner redemption')
        assert redeem_code(db,email,retry_code,new,encode_password,now=now)=={'ok':True}
        cancel_owner(db,owner)
    assert acknowledge(connection,pending,accepted=True,now=now)=='stale'
    assert not queued() and active_digest() is None
    with closing(connection()) as db:
        assert [r[0] for r in db.execute('SELECT owner FROM session')]==[other]
        assert valid_password(new,db.execute('SELECT secret FROM account WHERE id=?',(owner,)).fetchone()[0])
        assert valid_password(original,db.execute('SELECT secret FROM account WHERE id=?',(other,)).fetchone()[0])
    print('PASS PostgreSQL dispatch: correct owner reset, sessions revoked, stale worker cannot revive token')

    queue()
    assert poll(keyring={})=='retry'
    now+=30
    assert poll(keyring={'test-v1':b'x'*32})=='retry'
    now+=60
    assert poll()=='accepted'
    now+=100
    queue()
    now+=EMAIL_LIFETIME
    assert poll()=='idle' and not queued()
    try:
        poll(object())
    except TypeError:
        pass
    else:
        raise AssertionError('live provider unexpectedly accepted')
    print('PASS PostgreSQL dispatch: key mismatch, expiry and memory-only transport')

    queue()
    assert queued()
    # This is the explicit cancellation hook on a synthetic copy equivalent;
    # actual pg_dump/restore integration is a separate operational lane.
    with transaction(connection) as db:
        clear_restored_dispatch(db)
        db.execute('DELETE FROM email_recovery')
        db.execute('DELETE FROM recovery')
        db.execute('DELETE FROM session')
    assert poll()=='idle' and not queued()
    with closing(connection()) as db:
        for table in ('email_recovery','recovery','session'):
            assert db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0]==0
    lab.storage.initialize()
    print('PASS PostgreSQL dispatch: explicit purging hook and marker still recognized; no backup claim')


if __name__=='__main__':
    run(os.environ['NAGORA_QA_POSTGRES_DSN'])
