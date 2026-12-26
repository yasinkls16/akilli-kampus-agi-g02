"""Görev 6: ardışık HTTP/1.1 ölçümü. Her istek için stdout'a bir CSV satırı yazar.

client1 içinde standart girdiden çalışır:
  docker compose exec -T client1 python -u - --exp-id ... < scripts/http_measure.py
Bütün istekler tek kalıcı bağlantıyı kullanır; bağlantı koparsa sonraki istek yenisini açar.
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

FIELDS = ("schema_version", "exp_id", "repeat", "profile", "phase", "seq", "started_at",
          "duration_ms", "success", "status", "http_version", "timeout", "error",
          "new_connection", "connect_ms", "instance")
VERSIONS = {10: "HTTP/1.0", 11: "HTTP/1.1"}


class Client:
    def __init__(self, url, ca, timeout, expect):
        parts = urlsplit(url)
        self.host, self.port, self.path = parts.hostname, parts.port or 443, parts.path or "/"
        self.timeout, self.expect = timeout, expect
        self.context = ssl.create_default_context(cafile=ca)  # zincir ve ad doğrulaması açık
        self.context.set_alpn_protocols(["http/1.1"])
        self.conn = None

    def close(self):
        if self.conn is not None:
            self.conn.close()
            self.conn = None

    def request(self):
        """Tek istek; süre bağlantı açılmışsa onu da kapsar. Hata olursa kayda geçer, yutulmaz."""
        row = dict.fromkeys(FIELDS, "")
        row.update(success=False, timeout=False, new_connection=self.conn is None, started_at=time.time())
        start = time.perf_counter()

        def remaining():
            left = self.timeout - (time.perf_counter() - start)
            if left <= 0:
                raise TimeoutError("toplam süre sınırı")
            return left

        try:
            if self.conn is None:
                self.conn = http.client.HTTPSConnection(self.host, self.port, timeout=remaining(),
                                                        context=self.context)
                self.conn.connect()
                row["connect_ms"] = 1000 * (time.perf_counter() - start)
            self.conn.sock.settimeout(remaining())
            self.conn.request("GET", self.path)
            response = self.conn.getresponse()
            row["status"] = response.status
            row["http_version"] = VERSIONS.get(response.version, str(response.version))
            row["instance"] = response.getheader("X-Instance", "")
            if self.conn.sock is not None:
                self.conn.sock.settimeout(remaining())
            body = response.read()
            remaining()
            closing = response.will_close
            if response.status != 200 or response.version != 11:
                row["error"] = "beklenmeyen durum veya sürüm"
            elif json.loads(body).get("message") != self.expect:
                row["error"] = "beklenmeyen gövde"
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
        row["duration_ms"] = 1000 * (time.perf_counter() - start)
        return row


def main(argv=None, out=sys.stdout):
    parser = argparse.ArgumentParser()
    parser.add_argument("--exp-id", required=True)
    parser.add_argument("--repeat", type=int, required=True)
    parser.add_argument("--profile", required=True)
    parser.add_argument("--url", required=True)
    parser.add_argument("--ca", required=True)
    parser.add_argument("--expect", default="pong", help="JSON gövdesindeki message değeri")
    parser.add_argument("--warmup", type=int, default=10)
    parser.add_argument("--count", type=int, default=100)
    parser.add_argument("--interval", type=float, default=0.2, help="yanıttan sonraki bekleme (s)")
    parser.add_argument("--timeout", type=float, default=5.0)
    args = parser.parse_args(argv)
    client = Client(args.url, args.ca, args.timeout, args.expect)
    writer = csv.DictWriter(out, FIELDS, lineterminator="\n")
    writer.writeheader()
    for phase, count in (("warmup", args.warmup), ("measure", args.count)):
        for seq in range(1, count + 1):
            row = client.request()
            row.update(schema_version=1, exp_id=args.exp_id, repeat=args.repeat,
                       profile=args.profile, phase=phase, seq=seq)
            for name in ("success", "timeout", "new_connection"):
                row[name] = str(row[name]).lower()
            for name in ("duration_ms", "connect_ms"):
                if row[name] != "":
                    row[name] = f"{row[name]:.3f}"
            row["started_at"] = f"{row['started_at']:.6f}"
            writer.writerow(row)
            out.flush()
            time.sleep(args.interval)
    client.close()


if __name__ == "__main__":
    main()
