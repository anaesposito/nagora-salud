"""Local socket proof of admission, absolute slow-header deadline and recovery."""
import http.client
import os
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from http_boundary_qa import install_boundary
from server import make_server


class HTTPBoundaryQATests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = patch.dict(os.environ, {'NAGORA_QA_HTTP_BOUNDARY': '1',
                                          'NAGORA_DEMO_ONLY': '1',
                                          'RENDER': 'false',
                                          'RENDER_EXTERNAL_URL': '',
                                          'NAGORA_ORIGIN': ''})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.httpd = make_server(Path(self.temp.name)/'qa.sqlite', port=0)
        self.addCleanup(self.httpd.server_close)

    def start(self, limit=1, deadline=0.8):
        install_boundary(self.httpd, max_workers=limit, header_deadline=deadline)
        self.started = threading.Event()
        self.dispatched = threading.Event()
        base = self.httpd.RequestHandlerClass

        class Observed(base):
            def handle_one_request(inner):
                self.started.set()
                return super().handle_one_request()

            def do_GET(inner):
                self.dispatched.set()
                return super().do_GET()

        self.httpd.RequestHandlerClass = Observed
        thread = threading.Thread(target=self.httpd.serve_forever, kwargs={'poll_interval': 0.01}, daemon=True)
        thread.start()
        self.addCleanup(thread.join, 2)
        self.addCleanup(self.httpd.shutdown)

    def conn(self):
        sock = socket.create_connection(self.httpd.server_address, timeout=2)
        self.addCleanup(sock.close)
        return sock

    def request_config(self):
        c = http.client.HTTPConnection(*self.httpd.server_address, timeout=1)
        try:
            c.request('GET', '/api/config')
            response = c.getresponse()
            return response.status, response.read()
        finally:
            c.close()

    def assert_closed(self, sock):
        try:
            self.assertEqual(sock.recv(4096), b'')
        except ConnectionResetError:
            pass

    def healthy_after_release(self):
        end = time.monotonic()+2
        while time.monotonic() < end:
            try:
                status, body = self.request_config()
                self.assertEqual(status, 200)
                self.assertIn(b'"demoOnly": true', body)
                return
            except (OSError, http.client.HTTPException):
                time.sleep(.03)
        self.fail('Worker capacity did not recover')

    def test_saturation_rejects_unread_connection_then_recovers(self):
        self.start(deadline=2)
        stalled = self.conn()
        self.assertTrue(self.started.wait(1))
        self.assert_closed(self.conn())
        stalled.close()
        self.healthy_after_release()

    def test_absolute_header_deadline_even_with_continued_bytes(self):
        self.start()
        stalled = self.conn()
        stalled.sendall(b'GET /api/config HTTP/1.1\r\nX-Slow: ')
        self.assertTrue(self.started.wait(1))
        start = time.monotonic()
        for _ in range(20):
            time.sleep(.08)
            try:
                stalled.sendall(b'x')
            except OSError:
                break
        self.assert_closed(stalled)
        self.assertLess(time.monotonic()-start, 1.8)
        self.assertFalse(self.dispatched.is_set())
        self.healthy_after_release()

    def test_complete_request_keeps_existing_demo_gate(self):
        self.start()
        status, body = self.request_config()
        self.assertEqual(status, 200)
        self.assertIn(b'"demoOnly": true', body)

    def test_no_implicit_or_duplicate_installation(self):
        with patch.dict(os.environ, {'RENDER': 'true'}):
            with self.assertRaises(ValueError):
                install_boundary(self.httpd)
        with patch.dict(os.environ, {'NAGORA_QA_HTTP_BOUNDARY': '0'}):
            with self.assertRaises(ValueError):
                install_boundary(self.httpd)
        with self.assertRaises(ValueError):
            install_boundary(self.httpd, max_workers=0)
        install_boundary(self.httpd)
        with self.assertRaises(ValueError):
            install_boundary(self.httpd)
