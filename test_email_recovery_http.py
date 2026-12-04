"""HTTP acceptance tests with a memory transport injected only from this test."""
import os
import tempfile
import threading
import unittest
from contextlib import closing, contextmanager
from pathlib import Path
from unittest.mock import patch

from domain import connect
from server import make_server
from test_app import Client
from test_email_recovery import MemoryTransport


@contextmanager
def recovery_server(database, transport=None, demo=False):
    env = dict(NAGORA_DEMO_ONLY='1' if demo else '0', RENDER='false',
               RENDER_EXTERNAL_URL='', NAGORA_ORIGIN='')
    with patch.dict(os.environ, env):
        server = make_server(database, port=0, recovery_transport=transport)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class EmailRecoveryHTTPTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / 'recovery.sqlite'
        self.transport = MemoryTransport()
        self.creds = dict(email='qa-recovery@example.test', name='Cuenta ficticia',
                          password='fictional original password')
        self.new_password = 'fictional replacement password'

    def test_entire_public_flow_and_offline_alternative_revocation(self):
        with recovery_server(self.path, self.transport) as server:
            self.assertTrue(Client(server).call('/api/config')['emailRecovery'])
            owner = Client(server)
            owner.call('/api/register', self.creds)
            offline = owner.call('/api/recovery', {'password':self.creds['password']})['code']
            anonymous = Client(server)
            unknown = anonymous.call('/api/recovery/email/request', {'email':'unknown@example.test'})
            known = anonymous.call('/api/recovery/email/request', {'email':self.creds['email']})
            self.assertEqual(unknown, known)
            code = self.transport.outbox[-1][1]
            self.assertNotIn(code, str(known))
            reset = dict(email=self.creds['email'], code=code, password=self.new_password)
            anonymous.call('/api/recovery/email/reset', {**reset,'code':'bad'}, expected=400)
            anonymous.call('/api/recovery/email/reset', reset)
            anonymous.call('/api/recovery/email/reset', reset, expected=400)
            owner.call('/api/state', expected=401)
            anonymous.call('/api/reset', {**reset,'code':offline}, expected=400)
            anonymous.call('/api/login', self.creds, expected=400)
            anonymous.call('/api/login', {**self.creds,'password':self.new_password})
            self.assertEqual(anonymous.call('/api/state')['profile']['name'],self.creds['name'])
            anonymous.call('/api/recovery/email/request', {'email':self.creds['email']})
            code2 = self.transport.outbox[-1][1]
            offline2 = anonymous.call('/api/recovery', {'password':self.new_password})['code']
            Client(server).call('/api/reset', {**reset, 'code':offline2,
                                               'password':'fictional final password'})
            Client(server).call('/api/recovery/email/reset', {**reset,'code':code2}, expected=400)

    def test_disabled_transport_and_demo_mode_do_not_issue_codes(self):
        with recovery_server(self.path) as server:
            self.assertFalse(Client(server).call('/api/config')['emailRecovery'])
            Client(server).call('/api/register', self.creds)
            denied = Client(server).call('/api/recovery/email/request', self.creds, expected=404)
            self.assertEqual(denied, Client(server).call('/api/recovery/email/request',
                {'email':'unknown@example.test'}, expected=404))
        with recovery_server(self.path, self.transport, demo=True) as server:
            self.assertFalse(Client(server).call('/api/config')['emailRecovery'])
            Client(server).call('/api/recovery/email/request', self.creds, expected=404)
            Client(server).call('/api/recovery/email/reset', self.creds, expected=404)
        self.assertEqual(self.transport.outbox, [])
        with closing(connect(self.path)) as db:
            self.assertEqual(db.execute('SELECT COUNT(*) FROM email_recovery').fetchone()[0],0)

    def test_rate_limit_origin_and_expired_code(self):
        with recovery_server(self.path, self.transport) as server:
            owner = Client(server)
            owner.call('/api/register', self.creds)
            anonymous = Client(server)
            data = {'email':self.creds['email']}
            anonymous.call('/api/recovery/email/request', data, expected=403,
                           origin='https://attacker.example')
            anonymous.call('/api/recovery/email/request', data)
            code = self.transport.outbox[-1][1]
            with closing(connect(self.path)) as db, db:
                db.execute('UPDATE email_recovery SET requested=1, expires=2')
            anon_reset=dict(**data, code=code, password=self.new_password)
            anonymous.call('/api/recovery/email/reset', anon_reset, expected=400)
            # Registration, request and failed redemption count toward the existing
            # identifier budget. Repeated requests must not bypass it.
            for _ in range(17):
                anonymous.call('/api/recovery/email/request', data)
            anonymous.call('/api/recovery/email/request', data, expected=429)
            self.assertEqual(len(self.transport.outbox),2)


if __name__ == '__main__':
    unittest.main()
