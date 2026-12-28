"""failover_probe.py ve analyze_failover.py birim testleri."""
import csv
import io
import json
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
import analyze_failover  # noqa: E402
import failover_probe  # noqa: E402


class MockPortalHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    counter = 0

    def do_GET(self):
        MockPortalHandler.counter += 1
        if self.path == "/slow":
            time.sleep(0.4)
        if self.path == "/mismatch":
            header_inst, body_inst = "app1", "app2"
        else:
            inst = "app1" if MockPortalHandler.counter % 2 == 1 else "app2"
            header_inst, body_inst = inst, inst
        status = 502 if self.path == "/badgw" else 200
        body = json.dumps({"instance": body_inst, "message": "pong"}).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Instance", header_inst)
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


class FailoverProbeTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        cls.ca, key = f"{cls.tmp.name}/ca.crt", f"{cls.tmp.name}/ca.key"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
             "-keyout", key, "-out", cls.ca, "-subj", "/CN=127.0.0.1",
             "-addext", "subjectAltName=IP:127.0.0.1"],
            check=True, capture_output=True,
        )
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(cls.ca, key)
        cls.server = QuietServer(("127.0.0.1", 0), MockPortalHandler)
        cls.server.socket = context.wrap_socket(cls.server.socket, server_side=True)
        cls.port = cls.server.server_port
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()

        # Farklı SAN'lı ikinci sunucu: sertifika ad doğrulama reddini IPv4 üzerinden hızlı sınar.
        cls.wrong_ca, wrong_key = f"{cls.tmp.name}/wrong.crt", f"{cls.tmp.name}/wrong.key"
        subprocess.run(
            ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2",
             "-keyout", wrong_key, "-out", cls.wrong_ca, "-subj", "/CN=portal.g02.test",
             "-addext", "subjectAltName=DNS:portal.g02.test"],
            check=True, capture_output=True,
        )
        wrong_ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        wrong_ctx.load_cert_chain(cls.wrong_ca, wrong_key)
        cls.wrong_server = QuietServer(("127.0.0.1", 0), MockPortalHandler)
        cls.wrong_server.socket = wrong_ctx.wrap_socket(cls.wrong_server.socket, server_side=True)
        cls.wrong_port = cls.wrong_server.server_port
        threading.Thread(target=cls.wrong_server.serve_forever, daemon=True).start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.wrong_server.shutdown()
        cls.wrong_server.server_close()
        cls.tmp.cleanup()

    def run_probe(self, path="/ping", duration=0.2, interval=0.05, timeout=1.0, port=None, ca=None):
        out = io.StringIO()
        failover_probe.main(
            ["--exp-id", "g02-failover-r1", "--repeat", "1",
             "--url", f"https://127.0.0.1:{port or self.port}{path}", "--ca", ca or self.ca,
             "--duration", str(duration), "--interval", str(interval), "--timeout", str(timeout)],
            out,
        )
        return list(csv.DictReader(io.StringIO(out.getvalue())))

    def test_round_robin_success_and_pacing(self):
        MockPortalHandler.counter = 0
        rows = self.run_probe(duration=0.2, interval=0.05)
        self.assertEqual(len(rows), 4)
        self.assertTrue(all(r["success"] == "true" and r["status"] == "200" for r in rows))
        self.assertEqual([r["instance"] for r in rows], ["app1", "app2", "app1", "app2"])
        self.assertEqual([r["new_connection"] for r in rows], ["true", "false", "false", "false"])

    def test_timeout_and_502_and_instance_mismatch_fail(self):
        slow = self.run_probe("/slow", duration=0.1, interval=0.1, timeout=0.15)
        self.assertEqual((slow[0]["success"], slow[0]["timeout"]), ("false", "true"))
        bad = self.run_probe("/badgw", duration=0.1, interval=0.1)
        self.assertEqual((bad[0]["success"], bad[0]["status"]), ("false", "502"))
        mis = self.run_probe("/mismatch", duration=0.1, interval=0.1)
        self.assertEqual((mis[0]["success"], mis[0]["error"]), ("false", "örnek kimliği uyuşmazlığı"))

    def test_hostname_verification_rejects_mismatch(self):
        rows = self.run_probe(port=self.wrong_port, ca=self.wrong_ca, duration=0.1, interval=0.1)
        self.assertEqual(rows[0]["error"], "SSLCertVerificationError")


def make_row(seq, started_at, duration_ms, instance, success="true", timeout="false"):
    return {
        "schema_version": "1",
        "exp_id": "g02-failover-r1",
        "repeat": "1",
        "seq": str(seq),
        "t_rel_s": f"{started_at - 1000.0:.3f}",
        "started_at": f"{started_at:.6f}",
        "duration_ms": f"{duration_ms:.3f}",
        "success": success,
        "status": "200" if success == "true" else "502",
        "http_version": "HTTP/1.1",
        "timeout": timeout,
        "error": "" if success == "true" else "error",
        "new_connection": "false",
        "connect_ms": "",
        "instance": instance if success == "true" else "",
    }


class AnalyzeFailoverTest(unittest.TestCase):
    def sample_run(self, include_failure=False, app1_returns=True, repeat=1):
        t0 = 1000.0
        events = {
            "exp_id": f"g02-failover-r{repeat}-20261228",
            "repeat": repeat,
            "run_start_at": t0,
            "stop_cmd_at": t0 + 30.0,
            "stop_done_at": t0 + 30.3,
            "start_cmd_at": t0 + 60.0,
            "start_done_at": t0 + 60.4,
            "app1_healthy_at": t0 + 62.0,
            "run_end_at": t0 + 90.0,
        }
        rows = []
        for s in range(90):
            ts = t0 + s
            if s < 30:
                inst = "app1" if s % 2 == 0 else "app2"
                rows.append(make_row(s + 1, ts, 1.5, inst))
            elif s < 60:
                if include_failure and s == 30:
                    rows.append(make_row(s + 1, ts, 505.0, "", success="false", timeout="false"))
                else:
                    dur = 120.0 if s == 30 else 1.8
                    rows.append(make_row(s + 1, ts, dur, "app2"))
            else:
                # app1 returns at s == 63 (3.0 s after start_cmd_at)
                if app1_returns and s >= 63 and s % 2 == 1:
                    rows.append(make_row(s + 1, ts, 1.6, "app1"))
                else:
                    rows.append(make_row(s + 1, ts, 1.6, "app2"))
        return rows, events

    def test_zero_failure_failover_and_recovery_time(self):
        rows, events = self.sample_run(include_failure=False, app1_returns=True)
        summary, _, _ = analyze_failover.analyze_run(rows, events)
        self.assertEqual(summary["total_requests"], 90)
        self.assertEqual(summary["total_failures"], 0)
        self.assertEqual((summary["pre_app1"], summary["pre_app2"]), (15, 15))
        self.assertEqual((summary["outage_app1_after_stop"], summary["outage_app2"]), (0, 30))
        self.assertAlmostEqual(summary["outage_max_ms"], 120.0)
        self.assertAlmostEqual(summary["first_app2_after_stop_s"], 0.0)
        self.assertAlmostEqual(summary["recovery_time_s"], 3.0)
        self.assertAlmostEqual(summary["recovery_from_start_done_s"], 2.6)
        self.assertTrue(summary["app1_returned"])

    def test_outage_failure_and_unrecovered_app1(self):
        rows, events = self.sample_run(include_failure=True, app1_returns=False)
        summary, _, _ = analyze_failover.analyze_run(rows, events)
        self.assertEqual(summary["outage_failures"], 1)
        self.assertAlmostEqual(summary["first_app2_after_stop_s"], 1.0)
        self.assertFalse(summary["app1_returned"])
        self.assertIsNone(summary["recovery_time_s"])

    def test_cli_writes_summary_csv_and_json(self):
        with tempfile.TemporaryDirectory() as tmp:
            batch = Path(tmp) / "raw" / "20261228T120000"
            batch.mkdir(parents=True)
            out_dir = Path(tmp) / "out"
            (batch / "manifest.json").write_text('{"batch":"20261228T120000"}\n', encoding="utf-8")
            for r in (1, 2, 3):
                rows, events = self.sample_run(repeat=r)
                with (batch / f"{events['exp_id']}.csv").open("w", newline="", encoding="utf-8") as f:
                    w = csv.DictWriter(f, list(rows[0].keys()), lineterminator="\n")
                    w.writeheader()
                    w.writerows(rows)
                (batch / f"{events['exp_id']}_events.json").write_text(json.dumps(events), encoding="utf-8")

            analyze_failover.main(["--input", str(batch), "--out", str(out_dir), "--no-figures"])
            data = json.loads((out_dir / "summary" / "failover_summary.json").read_text(encoding="utf-8"))
            self.assertEqual(len(data["runs"]), 3)
            self.assertTrue(data["summary"]["all_app1_returned"])
            self.assertAlmostEqual(data["summary"]["recovery_time_s"]["mean"], 3.0)
            self.assertTrue((out_dir / "summary" / "failover_runs.csv").exists())
            self.assertTrue((out_dir / "summary" / "failover_summary.csv").exists())


if __name__ == "__main__":
    unittest.main()
