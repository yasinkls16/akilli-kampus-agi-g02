"""Görev 8: failover sırasında sabit aralıklı HTTP/1.1 ölçümü. Her istek için stdout'a bir CSV satırı yazar.

client1 içinde standart girdiden çalışır:
  docker compose exec -T client1 python -u - --exp-id ... < scripts/failover_probe.py
Monotonik saatle sabit aralıkta (varsayılan 1 Hz) istek atar; TLS zinciri ve sunucu adı doğrulanır.
"""
import argparse
import csv
import http.client
import json
import socket
import ssl
import sys
import time
from urllib.parse import urlsplit

FIELDS = (
    "schema_version", "exp_id", "repeat", "seq", "t_rel_s", "started_at",
    "duration_ms", "success", "status", "http_version", "timeout", "error",
    "new_connection", "connect_ms", "instance",
)
VERSIONS = {10: "HTTP/1.0", 11: "HTTP/1.1"}


class ProbeClient:
    def __init__(self, url, ca, timeout, expect):
        parts = urlsplit(url)
        self.host, self.port, self.path = parts.hostname, parts.port or 443, parts.path or "/"
        self.timeout, self.expect = timeout, expect
        self.context = ssl.create_default_context(cafile=ca)
        self.context.set_alpn_protocols(["http/1.1"])
        self.conn = None

    def close(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def request(self, t0_mono):
        """Tek istek; hata ve zaman aşımı kayda geçer, bağlantı sıfırlanır."""
        row = dict.fromkeys(FIELDS, "")
        start_mono = time.perf_counter()
        row.update(
            success=False,
            timeout=False,
            new_connection=self.conn is None,
            started_at=time.time(),
            t_rel_s=start_mono - t0_mono,
        )

        def remaining():
            left = self.timeout - (time.perf_counter() - start_mono)
            if left <= 0:
                raise TimeoutError("toplam süre sınırı")
            return left

        try:
            if self.conn is None:
                self.conn = http.client.HTTPSConnection(
                    self.host, self.port, timeout=remaining(), context=self.context
                )
                self.conn.connect()
                row["connect_ms"] = 1000 * (time.perf_counter() - start_mono)
            self.conn.sock.settimeout(remaining())
            self.conn.request("GET", self.path)
            response = self.conn.getresponse()
            row["status"] = response.status
            row["http_version"] = VERSIONS.get(response.version, str(response.version))
            header_instance = response.getheader("X-Instance", "")
            row["instance"] = header_instance
            if self.conn.sock is not None:
                self.conn.sock.settimeout(remaining())
            body = response.read()
            remaining()
            closing = response.will_close
            if response.status != 200 or response.version != 11:
                row["error"] = "beklenmeyen durum veya sürüm"
            else:
                payload = json.loads(body)
                body_instance = payload.get("instance", "")
                if not header_instance and body_instance:
                    row["instance"] = body_instance
                if payload.get("message") != self.expect:
                    row["error"] = "beklenmeyen gövde"
                elif header_instance and body_instance and header_instance != body_instance:
                    row["error"] = "örnek kimliği uyuşmazlığı"
                else:
                    row["success"] = True
            if closing:
                self.close()
        except (socket.timeout, TimeoutError):
            row.update(timeout=True, error="timeout")
            self.close()
        except (OSError, http.client.HTTPException, ValueError, AttributeError) as exc:
            row["error"] = type(exc).__name__
            self.close()
        row["duration_ms"] = 1000 * (time.perf_counter() - start_mono)
        return row


def main(argv=None, out=sys.stdout):
    parser = argparse.ArgumentParser()
    parser.add_argument("--exp-id", required=True)
    parser.add_argument("--repeat", type=int, required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--ca", required=True)
    parser.add_argument("--expect", default="pong", help="JSON gövdesindeki message değeri")
    parser.add_argument("--duration", type=float, default=90.0, help="toplam pencere süresi (s)")
    parser.add_argument("--interval", type=float, default=1.0, help="istek aralığı (s)")
    parser.add_argument("--timeout", type=float, default=1.0, help="istek zaman aşımı (s)")
    args = parser.parse_args(argv)
    if args.interval <= 0 or args.duration <= 0 or args.timeout <= 0:
        raise SystemExit("duration, interval ve timeout pozitif olmalı")

    count = max(1, int(round(args.duration / args.interval)))
    client = ProbeClient(args.url, args.ca, args.timeout, args.expect)
    writer = csv.DictWriter(out, FIELDS, lineterminator="\n")
    writer.writeheader()
    out.flush()

    t0_mono = time.perf_counter()
    try:
        for seq in range(1, count + 1):
            target = t0_mono + (seq - 1) * args.interval
            wait = target - time.perf_counter()
            if wait > 0:
                time.sleep(wait)
            row = client.request(t0_mono)
            row.update(schema_version=1, exp_id=args.exp_id, repeat=args.repeat, seq=seq)
            for name in ("success", "timeout", "new_connection"):
                row[name] = str(row[name]).lower()
            for name in ("duration_ms", "connect_ms"):
                if row[name] != "":
                    row[name] = f"{row[name]:.3f}"
            row["t_rel_s"] = f"{row['t_rel_s']:.3f}"
            row["started_at"] = f"{row['started_at']:.6f}"
            writer.writerow(row)
            out.flush()
    finally:
        client.close()


if __name__ == "__main__":
    main()
