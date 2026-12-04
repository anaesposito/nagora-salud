"""The demo gate rejects previously issued non-demo sessions after a restart."""
import os
import tempfile
import threading
import unittest
from contextlib import contextmanager
from pathlib import Path
from unittest.mock import patch

from domain import today
from server import make_server
from test_app import Client


@contextmanager
def local_server(database, demo_only):
    env = dict(NAGORA_DEMO_ONLY=demo_only, RENDER='false',
               RENDER_EXTERNAL_URL='', NAGORA_ORIGIN='')
    with patch.dict(os.environ, env):
        server = make_server(database, port=0)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield server
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=5)


class DemoOnlySessionTests(unittest.TestCase):
    def test_old_non_demo_session_is_blocked_after_demo_mode_restart(self):
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / 'gate.sqlite'
            with local_server(database, '0') as server:
                client = Client(server)
                creds = dict(name='QA ficticia', email='gate@example.test',
                             password='synthetic password')
                client.call('/api/register', creds)
                date = today().isoformat()
                client.call('/api/movements', dict(kind='income', source='Particular',
                    concept='QA ficticio', amount='2500', day=date, paid=True, paid_day=date))
                self.assertEqual(client.call('/api/state')['totals']['received'], 250000)
                token = client.cookie
                demo = Client(server)
                demo.call('/api/demo', {})
                demo_token = demo.cookie

            with local_server(database, '1') as server:
                old = Client(server)
                old.cookie = token
                self.assertTrue(old.call('/api/config')['demoOnly'])
                old.call('/api/state', expected=401)
                old.call('/api/profile', {'name':'Cambio ficticio'}, expected=401)
                old.call('/api/recovery', {'password':creds['password']}, expected=401)
                for path in ('/api/login', '/api/register', '/api/reset'):
                    Client(server).call(path, creds, expected=404)
                demo = Client(server)
                demo.cookie = demo_token
                self.assertTrue(demo.call('/api/state')['profile']['demo'])
                old.call('/api/demo', {})
                self.assertTrue(old.call('/api/state')['profile']['demo'])


if __name__ == '__main__':
    unittest.main()
