"""Proof of isolated, retryable recovery mail dispatch; no actual network."""
import sqlite3
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing
from pathlib import Path

from backup import copy_database
from domain import connect, initialize
from email_recovery import EMAIL_LIFETIME, redeem_code, request_code
from qa.recovery_dispatch import (SyntheticMemoryTransport, LEASE_SECONDS,
    acknowledge, cancel_owner, claim_one, clear_restored_dispatch, code_for,
    dispatch_one, enqueue, install_test_schema, transaction)
from server import encode_password, valid_password
from test_email_recovery import MemoryTransport


class RecoveryDispatchTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name)/'qa.sqlite'
        initialize(self.path)
        self.keys = {'test-v1': b'\xa5'*32}
        self.transport = SyntheticMemoryTransport()
        self.now = 1000
        self.email = 'dispatch@example.test'
        self.password = 'fictional original password'
        with transaction(self.path) as db:
            install_test_schema(db)
            self.owner = db.execute('INSERT INTO account(email,name,secret,demo) VALUES(?,?,?,0)',
                (self.email,'Ficticia',encode_password(self.password))).lastrowid
            self.other = db.execute('INSERT INTO account(email,name,secret,demo) VALUES(?,?,?,0)',
                ('other@example.test','Otra',encode_password(self.password))).lastrowid
            db.execute('INSERT INTO account(email,name,secret,demo) VALUES(?,?,?,1)',('demo@example.test','Demo',''))
            db.execute('INSERT INTO session VALUES(?,?,?)',('owner-session',self.owner,999999))
            db.execute('INSERT INTO session VALUES(?,?,?)',('other-session',self.other,999999))

    def queue(self, email=None, at=None, keys=None):
        with transaction(self.path) as db:
            return enqueue(db,email or self.email,'test-v1',self.keys if keys is None else keys,
                           now=self.now if at is None else at)

    def poll(self, transport=None, keys=None):
        return dispatch_one(self.path,transport or self.transport,
                            self.keys if keys is None else keys,clock=lambda:self.now)

    def queued(self):
        with closing(connect(self.path)) as db:
            return [dict(row) for row in db.execute('SELECT * FROM qa_recovery_dispatch')]

    def previous_token(self):
        prior = MemoryTransport()
        with transaction(self.path) as db:
            request_code(db,self.email,prior,now=self.now-100)
        return prior.outbox[0][1]

    def redeem_and_cancel(self, code, now=None):
        with transaction(self.path) as db:
            result=redeem_code(db,self.email,code,'fictional replacement password',encode_password,
                               now=self.now if now is None else now)
            cancel_owner(db,self.owner)
            return result

    def test_nullable_primary_key_is_rejected_in_both_sql_dialects(self):
        # SQLite permits NULL in non-rowid primary keys unless explicitly
        # declared NOT NULL; BIGINT is used for the PostgreSQL port.
        with self.assertRaises(sqlite3.IntegrityError):
            with transaction(self.path) as db:
                db.execute("""INSERT INTO qa_recovery_dispatch(owner,job,key_id,digest,requested,expires,due)
                              VALUES(NULL,?,?,?,?,?,?)""", ('a'*64, 'test-v1', 'b'*64, 1000, 1900, 1000))
        self.assertEqual(self.queued(),[])

    def test_neutral_metadata_only_and_rollback(self):
        neutral = self.queue('unknown@example.test')
        self.assertEqual(neutral,self.queue('demo@example.test'))
        self.assertEqual(self.queued(),[])
        with self.assertRaisesRegex(RuntimeError,'aborted'):
            with transaction(self.path) as db:
                self.assertEqual(neutral,enqueue(db,self.email,'test-v1',self.keys,now=self.now))
                raise RuntimeError('aborted')
        self.assertEqual(self.queued(),[])
        self.assertEqual(neutral,self.queue())
        item=self.queued()[0]
        code=code_for(item['job'],item['key_id'],self.keys)
        self.assertEqual(item['expires'], self.now+EMAIL_LIFETIME)
        self.assertNotIn(code,str(item))
        self.assertNotIn(self.email,str(item))
        self.assertNotIn(self.keys['test-v1'].hex(),str(item))
        self.assertNotIn(code,str(neutral))
        # Full persisted representation includes no plaintext code or key.
        with closing(connect(self.path)) as db:
            dump='\n'.join(db.iterdump())
        self.assertNotIn(code,dump)
        self.assertNotIn(self.keys['test-v1'].hex(),dump)

    def test_send_outside_write_lock_then_promotes_and_redeems(self):
        outer=self
        previous=self.previous_token()
        self.queue()
        class ProveLock(SyntheticMemoryTransport):
            def send_code(self,*args,**kwargs):
                with closing(connect(outer.path)) as db, db:
                    db.execute('PRAGMA busy_timeout=25')
                    db.execute('BEGIN IMMEDIATE')
                    # Another writer is not blocked by transport work.
                    db.execute('UPDATE account SET name=? WHERE id=?',('Other update',outer.other))
                    # The previous token remains active until actual acceptance.
                    digest=db.execute('SELECT digest FROM email_recovery WHERE owner=?',(outer.owner,)).fetchone()[0]
                    from qa.recovery_dispatch import digest_code
                    outer.assertEqual(digest,digest_code(previous))
                super().send_code(*args,**kwargs)
        transport=ProveLock()
        self.assertEqual(self.poll(transport),'accepted')
        self.assertEqual(self.queued(),[])
        code=next(iter(transport.messages.values()))[1]
        with self.assertRaisesRegex(ValueError,'incorrecto o venció'):
            self.redeem_and_cancel(previous)
        self.assertEqual(self.redeem_and_cancel(code),{'ok':True})
        with closing(connect(self.path)) as db:
            self.assertTrue(valid_password('fictional replacement password',db.execute(
                'SELECT secret FROM account WHERE id=?',(self.owner,)).fetchone()[0]))
            self.assertEqual([r[0] for r in db.execute('SELECT owner FROM session')],[self.other])

    def test_bounded_retry_preserves_previous_and_no_duplicate_pending(self):
        previous=self.previous_token()
        self.queue()
        job=self.queued()[0]['job']
        self.transport.fail=True
        self.assertEqual(self.poll(),'retry')
        self.assertEqual(self.poll(),'idle')
        self.now+=30
        self.queue()
        self.assertEqual(self.queued()[0]['job'],job)
        self.assertEqual(self.poll(),'retry')
        self.now+=60
        self.assertEqual(self.poll(),'discarded')
        self.assertEqual(self.queued(),[])
        self.assertEqual(self.transport.messages,{})
        self.assertEqual(self.redeem_and_cancel(previous),{'ok':True})

    def test_retry_after_worker_crash_uses_identical_code_and_delivery_id(self):
        self.queue()
        item=claim_one(self.path,now=self.now)
        code=code_for(item['job'],item['key_id'],self.keys)
        # Transport accepted; the process crashed before acknowledgement.
        self.transport.send_code(self.email,code,item['expires'],delivery_id=item['job'])
        self.assertEqual(self.poll(),'idle')
        self.now+=LEASE_SECONDS
        self.assertEqual(self.poll(),'accepted')
        self.assertEqual(self.transport.messages,{item['job']:(self.email,code,item['expires'])})
        self.assertEqual(acknowledge(self.path,item,accepted=True,now=self.now),'stale')
        self.assertEqual(self.redeem_and_cancel(code),{'ok':True})

    def test_concurrent_claim_has_single_lease_and_expiration_discards(self):
        self.queue()
        with ThreadPoolExecutor(max_workers=2) as pool:
            items=list(pool.map(lambda _:claim_one(self.path,now=self.now),(1,2)))
        self.assertEqual(sum(x is not None for x in items),1)
        self.now+=EMAIL_LIFETIME
        self.assertEqual(self.poll(),'idle')
        self.assertEqual(self.queued(),[])
        self.assertEqual(self.transport.messages,{})

    def test_completed_password_reset_cancels_claim_and_stale_worker_cannot_activate(self):
        previous=self.previous_token()
        self.queue()
        item=claim_one(self.path,now=self.now)
        self.redeem_and_cancel(previous)
        # Simulate an already in-flight worker, accepted after cancellation.
        self.assertEqual(acknowledge(self.path,item,accepted=True,now=self.now),'stale')
        with closing(connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM email_recovery').fetchone()[0],0)
        self.assertEqual(self.queued(),[])

    def test_key_missing_or_wrong_key_never_delivers(self):
        self.queue()
        self.assertEqual(self.poll(keys={}),'retry')
        self.now+=30
        self.assertEqual(self.poll(keys={'test-v1':b'x'*32}),'retry')
        self.assertEqual(self.transport.messages,{})
        self.now+=60
        self.assertEqual(self.poll(),'accepted')
        self.assertEqual(len(self.transport.messages),1)

    def test_restore_explicit_hook_clears_queue_and_credentials(self):
        self.previous_token()
        self.queue()
        backup=self.path.with_name('backup.sqlite')
        restored=self.path.with_name('restored.sqlite')
        copy_database(self.path,backup)
        copy_database(backup,restored,restore=True)
        # Prototype is not a production migration. Integration must make this
        # purge atomic with existing restoration credential revocation before traffic.
        with transaction(restored) as db:
            clear_restored_dispatch(db)
        self.assertEqual(dispatch_one(restored,self.transport,self.keys,clock=lambda:self.now),'idle')
        with closing(connect(restored)) as db:
            for table in ('qa_recovery_dispatch','email_recovery','recovery','session'):
                self.assertEqual(db.execute('SELECT COUNT(*) FROM '+table).fetchone()[0],0)

    def test_transport_cannot_be_live_and_other_account_data_is_not_redeemed(self):
        self.queue()
        with self.assertRaises(TypeError):
            dispatch_one(self.path,object(),self.keys,clock=lambda:self.now)
        self.assertEqual(self.poll(),'accepted')
        code=next(iter(self.transport.messages.values()))[1]
        with transaction(self.path) as db:
            with self.assertRaisesRegex(ValueError,'incorrecto o venció'):
                redeem_code(db,'other@example.test',code,'fictional replacement password',encode_password,now=self.now)
        self.assertEqual(self.redeem_and_cancel(code),{'ok':True})


if __name__ == '__main__':
    unittest.main()
