"""http_measure.py birim testleri: yerel TLS sunucusuna karşı başarı, timeout, hata ve yeniden bağlanma."""
import csv
import io
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import http_measure  # noqa: E402


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def do_GET(self):
        if self.path == "/slow":
            time.sleep(0.6)
        status = 503 if self.path == "/down" else 200
        body = b'{"message": "baska"}' if self.path == "/wrong" else b'{"message": "pong"}'
        self.send_response(status)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Instance", "app1")
        self.end_headers()
        try:
            self.wfile.write(body)
        except OSError:
            pass

    def log_message(self, *args):
        pass


class QuietServer(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):
        pass


class HttpMeasureTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.ca, key = f"{cls.tmp.name}/ca.crt", f"{cls.tmp.name}/ca.key"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
                        "-keyout", key, "-out", cls.ca, "-subj", "/CN=localhost",
                        "-addext", "subjectAltName=DNS:localhost"], check=True, capture_output=True)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cls.ca, key)
        cls.server = QuietServer(("127.0.0.1", 0), Handler)
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True)
        cls.port = cls.server.server_port
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.tmp.cleanup()

    def measure(self, path="/ping", host="localhost", port=None, count=3, timeout=2.0):
        out = io.StringIO()
        http_measure.main(["--exp-id", "t", "--repeat", "1", "--profile", "P0",
                           "--url", f"https://{host}:{port or self.port}{path}", "--ca", self.ca,
                           "--warmup", "1", "--count", str(count), "--interval", "0",
                           "--timeout", str(timeout)], out)
        return list(csv.DictReader(io.StringIO(out.getvalue())))

    def test_success_reuses_one_connection(self):
        rows = self.measure()
        self.assertEqual([r["phase"] for r in rows], ["warmup", "measure", "measure", "measure"])
        self.assertEqual([r["new_connection"] for r in rows], ["true", "false", "false", "false"])
        self.assertTrue(all(r["success"] == "true" and r["http_version"] == "HTTP/1.1"
                            and r["status"] == "200" and r["instance"] == "app1" for r in rows))

    def test_timeout_is_recorded_and_reconnects(self):
        rows = self.measure("/slow", count=1, timeout=0.3)
        for row in rows:
            self.assertEqual((row["success"], row["timeout"], row["new_connection"]), ("false", "true", "true"))
            self.assertGreaterEqual(float(row["duration_ms"]), 290)
            self.assertLess(float(row["duration_ms"]), 550)

    def test_wrong_status_and_body_are_failures(self):
        self.assertEqual({(r["success"], r["status"]) for r in self.measure("/down")}, {("false", "503")})
        self.assertEqual({(r["success"], r["status"]) for r in self.measure("/wrong")}, {("false", "200")})

    def test_certificate_name_is_verified(self):
        rows = self.measure(host="127.0.0.1", count=1)
        self.assertEqual({r["error"] for r in rows}, {"SSLCertVerificationError"})

    def test_refused_connection_is_a_failure_not_timeout(self):
        rows = self.measure(port=1, count=1)
        self.assertEqual({(r["success"], r["timeout"], r["error"]) for r in rows},
                         {("false", "false", "ConnectionRefusedError")})


if __name__ == "__main__":
    unittest.main()
