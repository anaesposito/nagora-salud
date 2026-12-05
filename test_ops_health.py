import contextlib
import io
import sqlite3
import tempfile
import unittest
from pathlib import Path
from threading import Thread
from unittest.mock import patch

from ops_health import check, main
from server import make_server


class HealthProbeTests(unittest.TestCase):
    def test_demo_gate_and_database_failure_without_credentials(self):
        with tempfile.TemporaryDirectory() as folder:
            database = Path(folder) / 'synthetic.sqlite'
            with make_server(database, port=0) as server:
                server.demo_only = True
                thread = Thread(target=server.serve_forever)
                thread.start()
                origin = f'http://127.0.0.1:{server.server_port}'
                try:
                    self.assertEqual(check(origin), 'healthy')
                    server.demo_only = False
                    self.assertEqual(check(origin), 'unexpected_gate')
                    server.demo_only = True
                    with contextlib.closing(sqlite3.connect(database)) as db:
                        db.execute('DROP TABLE session')
                    with patch('server.App.log_error') as log:
                        self.assertEqual(check(origin), 'protected_path_error')
                        log.assert_called_once_with('request_failed %s', 'OperationalError')
                finally:
                    server.shutdown()
                    thread.join()
            self.assertEqual(check(origin), 'http_unavailable')

    def test_invalid_origin_does_not_echo_input(self):
        with patch('sys.argv', ['ops_health', 'http://synthetic.invalid/private']):
            with contextlib.redirect_stdout(io.StringIO()) as output:
                self.assertEqual(main(), 1)
        self.assertEqual(output.getvalue(), 'nagora_health invalid_origin\n')
