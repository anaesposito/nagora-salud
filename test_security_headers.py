"""Regression tests for security response headers and cross-origin write protection."""
import os
import io
import socket
from contextlib import redirect_stderr
import tempfile
import threading
import unittest
from http.client import HTTPConnection
from pathlib import Path
from unittest.mock import patch

from server import make_server


class SecurityBoundaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.env = patch.dict(os.environ, {
            "NAGORA_DEMO_ONLY": "0",
            "RENDER": "false",
            "RENDER_EXTERNAL_URL": "",
            "NAGORA_ORIGIN": "",
        })
        self.env.start()
        self.server = make_server(Path(self.tmp.name) / "security.sqlite", port=0)
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self.env.stop()
        self.tmp.cleanup()

    def request(self, method, path, body=None, headers=None):
        connection = HTTPConnection("127.0.0.1", self.server.server_port, timeout=5)
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        status = response.status
        response_headers = dict(response.getheaders())
        response.read()
        connection.close()
        return status, response_headers

    def test_security_headers_on_public_routes(self):
        for path in ("/", "/api/config", "/app.js", "/style.css"):
            with self.subTest(path=path):
                status, headers = self.request("GET", path)
                self.assertEqual(status, 200)
                self.assertEqual(headers.get("X-Content-Type-Options"), "nosniff")
                self.assertEqual(headers.get("Referrer-Policy"), "no-referrer")
                self.assertEqual(headers.get("Cache-Control"), "no-store")
                self.assertIn("frame-ancestors 'none'", headers.get("Content-Security-Policy", ""))

    def test_malformed_http_does_not_log_or_reflect_request_tokens(self):
        marker = "SYNTHETIC_PRIVATE_MARKER"
        packets = [
            f"GET /?secret={marker} INVALID\r\n\r\n",
            f"{marker} / HTTP/1.1\r\nHost: localhost\r\n\r\n",
        ]
        for packet in packets:
            with self.subTest(packet=packet):
                log = io.StringIO()
                with redirect_stderr(log):
                    with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=5) as sock:
                        sock.sendall(packet.encode())
                        sock.shutdown(socket.SHUT_WR)
                        response = b""
                        while chunk := sock.recv(4096):
                            response += chunk
                self.assertNotIn(marker, log.getvalue())
                self.assertNotIn(marker.encode(), response)
                self.assertTrue(response)

    def test_ambiguous_or_truncated_body_cannot_create_demo_account(self):
        from contextlib import closing
        from domain import connect
        with closing(connect(self.server.database)) as db:
            before = db.execute("SELECT COUNT(*) FROM account").fetchone()[0]
        for framing in ("Content-Length: 10", "Content-Length: 2\r\nContent-Length: 2",
                        "Content-Length: 2\r\nTransfer-Encoding: chunked"):
            with self.subTest(framing=framing):
                with socket.create_connection(("127.0.0.1", self.server.server_port), timeout=5) as sock:
                    sock.sendall((f"POST /api/demo HTTP/1.1\r\nHost: localhost\r\n"
                                  f"Origin: {self.server.origin}\r\nContent-Type: application/json\r\n"
                                  f"{framing}\r\n\r\n{{}}").encode())
                    sock.shutdown(socket.SHUT_WR)
                    response = b""
                    while chunk := sock.recv(4096):
                        response += chunk
                self.assertIn(b" 400 ", response.split(b"\r\n", 1)[0])
        with closing(connect(self.server.database)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM account").fetchone()[0], before)

    def test_cross_origin_write_rejected(self):
        status, _ = self.request(
            "POST", "/api/login",
            body='{"email":"test@example.com","password":"invalid"}',
            headers={"Origin": "https://attacker.example", "Content-Type": "application/json"},
        )
        self.assertEqual(status, 403)

    def test_missing_origin_write_rejected(self):
        status, _ = self.request(
            "POST", "/api/login",
            body='{"email":"test@example.com","password":"invalid"}',
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(status, 403)


if __name__ == "__main__":
    unittest.main()
