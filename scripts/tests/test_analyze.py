"""analyze.py birim testleri: yüzdelik tanımı, başarısızlık/timeout sayımı, tekilleştirme ve hipotez kararı."""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import analyze  # noqa: E402


def http_row(seq, duration, success="true", timeout="false", phase="measure"):
    return {"exp_id": "e", "profile": "P1", "repeat": "1", "phase": phase, "seq": str(seq),
            "duration_ms": str(duration), "success": success, "timeout": timeout, "new_connection": "false"}


def sent(seq, sensor="sensor1", status="submitted"):
    return {"exp_id": "e", "profile": "P2", "repeat": 1, "qos": 0, "sensor_id": sensor, "seq": seq, "status": status}


def received(seq, latency, sensor="sensor1"):
    return {"exp_id": "e", "sensor_id": sensor, "seq": str(seq), "latency_ms": str(latency)}


class AnalyzeTest(unittest.TestCase):
    def test_p95_uses_ceil_rank(self):
        self.assertEqual(analyze.p95(range(1, 101)), 95)
        self.assertEqual(analyze.p95(range(1, 12)), 11)  # ceil(10.45) = 11
        self.assertEqual(analyze.p95([7]), 7)
        self.assertIsNone(analyze.p95([]))

    def test_http_keeps_failures_in_denominator(self):
        rows = [http_row(1, 900, phase="warmup"), http_row(1, 10), http_row(2, 30),
                http_row(3, 5000, "false", "true"), http_row(4, 1, "false")]
        run, durations = analyze.http_run(rows)
        self.assertEqual((run["requests"], run["success_pct"], run["timeouts"], run["other_failures"]), (4, 50, 1, 1))
        self.assertEqual((run["median_ms"], run["max_ms"], durations), (20, 30, [10.0, 30.0]))

    def test_mqtt_deduplicates_and_counts_unsent_as_lost(self):
        run, latency = analyze.mqtt_run(
            [sent(1), sent(2), sent(3, status="failed"), sent(1, "sensor2")],
            [received(1, 5), received(1, 900), received(2, 7), received(1, 6, "sensor2")])
        self.assertEqual((run["produced"], run["unique"], run["duplicates"], run["lost"]), (4, 3, 1, 1))
        self.assertEqual((run["delivery_pct"], run["sender_failed"], sorted(latency)), (75, 1, [5, 6, 7]))

    def test_mqtt_rejects_foreign_messages(self):
        with self.assertRaises(ValueError):
            analyze.mqtt_run([sent(1)], [received(2, 5)])

    def test_spread(self):
        self.assertEqual(analyze.spread([1, 2, 6]), {"mean": 3, "min": 1, "max": 6})
        self.assertIsNone(analyze.spread([1, None, 2])["mean"])

    def test_one_failed_criterion_rejects_hypothesis(self):
        def http(median, p95, peak):
            return {"median_ms": {"mean": median}, "p95_ms": {"mean": p95}, "max_ms": peak}

        def mqtt(delivery, tail):
            return {"delivery_pct": {"mean": delivery}, "over_200ms": tail}
        table = {"P0": http(1, 2, 3), "P1": http(51, 52, 60), "P2": http(51, 53, 300)}
        messages = {f"{p}/QoS{q}": mqtt(100, 2 if p == "P2" else 0) for p in ("P0", "P1", "P2") for q in (0, 1)}
        runs = {("P0", 1): ({"success_pct": 100}, [])}
        result = analyze.evaluate(table, messages, runs)
        self.assertTrue(result["H1"]["supported"] and result["H2"]["supported"])
        table["P2"] = http(51, 53, 100)
        messages["P2/QoS0"] = mqtt(98, 2)
        result = analyze.evaluate(table, messages, runs)
        self.assertEqual([c["id"] for h in result.values() for c in h["criteria"] if not c["met"]],
                         ["H1d", "H2a", "H2b"])


if __name__ == "__main__":
    unittest.main()
