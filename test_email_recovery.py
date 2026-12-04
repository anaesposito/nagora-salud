"""Password reset acceptance using only synthetic accounts and a memory transport."""
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, contextmanager
from pathlib import Path
import unittest

from backup import copy_database
from domain import connect, initialize
from email_recovery import (DeliveryUnavailable, EMAIL_LIFETIME, INVALID,
                            REQUEST_COOLDOWN, redeem_code, request_code)
from server import encode_password, valid_password
from test_app import Client
from test_demo_only_session import local_server


class MemoryTransport:
    def __init__(self):
        self.outbox = []
        self.fail = False

    def send_code(self, recipient, code, expires):
        if self.fail:
            raise DeliveryUnavailable()
        self.outbox.append((recipient, code, expires))


class EmailRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.path = Path(self.folder.name) / 'reset.sqlite'
        initialize(self.path)
        self.mail = MemoryTransport()
        self.email = 'recover@example.test'
        self.unknown = 'unknown@example.test'
        self.password = 'synthetic original password'
        self.new_password = 'synthetic replacement password'
        with self.transaction() as db:
            self.owner = db.execute('INSERT INTO account(email,name,secret,demo) VALUES(?,?,?,0)',
                (self.email, 'Ficticia', encode_password(self.password))).lastrowid
            self.other = db.execute('INSERT INTO account(email,name,secret,demo) VALUES(?,?,?,0)',
                ('other@example.test','Otra ficticia',encode_password(self.password))).lastrowid
            db.execute('INSERT INTO account(email,name,secret,demo) VALUES(?,?,?,1)',
                       ('demo@example.test','Demo',''))
            db.execute('INSERT INTO session VALUES(?,?,?)', ('session-owner', self.owner, 999999))
            db.execute('INSERT INTO session VALUES(?,?,?)', ('session-other', self.other, 999999))
            db.execute('INSERT INTO recovery(owner,digest,expires) VALUES(?,?,?)',
                       (self.owner,'offline-before',999999))

    @contextmanager
    def transaction(self):
        with closing(connect(self.path)) as db, db:
            db.execute('BEGIN IMMEDIATE')
            yield db

    def request(self, email=None, now=1000, transport='memory'):
        with self.transaction() as db:
            return request_code(db, email or self.email, self.mail if transport=='memory' else transport, now=now)

    def reset(self, email, code, now=1001, password=None):
        with self.transaction() as db:
            return redeem_code(db, email, code, password or self.new_password, encode_password, now=now)

    def test_neutral_response_no_plaintext_and_disabled_transport(self):
        disabled = self.request(transport=None)
        unknown = self.request(self.unknown)
        demo = self.request('demo@example.test')
        known = self.request('  RECOVER@EXAMPLE.TEST  ')
        self.assertEqual(disabled, unknown)
        self.assertEqual(unknown, known)
        self.assertEqual(demo, known)
        self.assertEqual(len(self.mail.outbox), 1)
        recipient, code, expires = self.mail.outbox[0]
        self.assertEqual(recipient, self.email)
        self.assertEqual(expires, 1000 + EMAIL_LIFETIME)
        self.assertNotIn(code, str(known))
        with self.transaction() as db:
            rows = db.execute('SELECT * FROM email_recovery').fetchall()
            self.assertEqual(len(rows), 1)
            self.assertNotEqual(rows[0]['digest'], code)
            self.assertEqual(len(rows[0]['digest']), 64)
            self.assertEqual(db.execute('SELECT digest FROM recovery WHERE owner=?',(self.owner,)).fetchone()[0], 'offline-before')

    def test_success_consumes_code_revokes_only_owner_and_changes_secret(self):
        self.request()
        code = self.mail.outbox[-1][1]
        self.assertEqual(self.reset(self.email, code), {'ok': True})
        with self.transaction() as db:
            row = db.execute('SELECT secret FROM account WHERE id=?',(self.owner,)).fetchone()
            self.assertTrue(valid_password(self.new_password,row['secret']))
            self.assertFalse(valid_password(self.password,row['secret']))
            self.assertEqual(db.execute('SELECT owner FROM session').fetchall()[0][0],self.other)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM recovery').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM email_recovery').fetchone()[0],0)
        with self.assertRaisesRegex(ValueError, 'incorrecto o venció'):
            self.reset(self.email, code)

    def test_wrong_account_and_expired_code_do_not_change_secret(self):
        self.request()
        code = self.mail.outbox[-1][1]
        for email, supplied, now in [
            (self.unknown, code, 1001),
            ('other@example.test', code, 1001),
            (self.email, 'invalid-code', 1001),
            (self.email, code, 1000 + EMAIL_LIFETIME)
        ]:
            with self.subTest(email=email, now=now):
                with self.assertRaisesRegex(ValueError, 'incorrecto o venció'):
                    self.reset(email, supplied, now)
        with self.transaction() as db:
            self.assertTrue(valid_password(self.password,db.execute('SELECT secret FROM account WHERE id=?',(self.owner,)).fetchone()[0]))
            self.assertEqual(db.execute('SELECT COUNT(*) FROM session').fetchone()[0],2)

    def test_cooldown_and_failed_delivery_preserve_previous_then_replace(self):
        first_response = self.request()
        first_code = self.mail.outbox[-1][1]
        self.assertEqual(first_response,self.request(now=1000+REQUEST_COOLDOWN-1))
        self.assertEqual(len(self.mail.outbox),1)
        self.mail.fail = True
        self.assertEqual(first_response,self.request(now=1000+REQUEST_COOLDOWN))
        with self.transaction() as db:
            self.assertEqual(db.execute('SELECT requested FROM email_recovery WHERE owner=?',(self.owner,)).fetchone()[0],1000)
        self.mail.fail = False
        self.request(now=1000+REQUEST_COOLDOWN)
        second_code = self.mail.outbox[-1][1]
        self.assertNotEqual(first_code, second_code)
        with self.assertRaisesRegex(ValueError, 'incorrecto o venció'):
            self.reset(self.email, first_code, now=1100)
        self.assertEqual(self.reset(self.email, second_code, now=1100),{'ok':True})

    def test_concurrent_requests_accept_one_delivery_per_cooldown(self):
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(lambda _: self.request(), (0,1)))
        self.assertEqual(results[0],results[1])
        self.assertEqual(len(self.mail.outbox),1)

    def test_concurrent_redemption_allows_only_one_success(self):
        self.request()
        code = self.mail.outbox[-1][1]
        def attempt(_):
            try:
                self.reset(self.email, code)
                return True
            except ValueError:
                return False
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertEqual(sorted(pool.map(attempt, (0,1))), [False,True])

    def test_http_registration_and_login_sessions_with_simulated_recovery(self):
        # HTTP already supports register/login, while request/redeem are deliberately
        # service-level until routes are integrated in the coordinated auth branch.
        with local_server(self.path, '0') as server:
            registered = Client(server)
            credentials = dict(email='registration@example.test', name='Registro QA',
                               password=self.password)
            registered.call('/api/register', credentials)
            old_session = Client(server)
            old_session.call('/api/login', credentials)
            self.assertEqual(old_session.call('/api/state')['profile']['name'], 'Registro QA')
            self.request(credentials['email'])
            code = self.mail.outbox[-1][1]
            self.reset(credentials['email'], code)
            registered.call('/api/state', expected=401)
            old_session.call('/api/state', expected=401)
            Client(server).call('/api/login', credentials, expected=400)
            updated = Client(server)
            updated.call('/api/login', {**credentials, 'password': self.new_password})
            self.assertEqual(updated.call('/api/state')['profile']['name'], 'Registro QA')

    def test_restore_revokes_the_new_credential_type(self):
        self.request()
        backup = Path(self.folder.name)/'backup.sqlite'
        restored = Path(self.folder.name)/'restored.sqlite'
        copy_database(self.path, backup)
        copy_database(backup, restored, restore=True)
        with closing(connect(restored)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM email_recovery').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM session').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM recovery').fetchone()[0],0)
            self.assertEqual(db.execute('SELECT COUNT(*) FROM account').fetchone()[0],3)


if __name__ == '__main__':
    unittest.main()
