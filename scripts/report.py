#!/usr/bin/env python3
"""results/summary/summary.json içindeki sayıları rapor taslağının işaretli bloklarına yazar.

  python3 scripts/report.py            docs/rapor-bolum-6-7.md dosyasını günceller
  python3 scripts/report.py --check    belge veriyle uyuşmuyorsa sıfır dışı kodla çıkar

Yalnız <!-- BEGIN:ad --> ... <!-- END:ad --> araları değişir; yorum metni elle yazılır.
"""
import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
DOC = ROOT / "docs/rapor-bolum-6-7.md"


def num(value, digits=2):
    return "—" if value in (None, "") else f"{float(value):.{digits}f}".replace(".", ",")


def ranged(item, digits=2):
    return f"{num(item['mean'], digits)} ({num(item['min'], digits)}–{num(item['max'], digits)})"


def table(header, rows):
    return "\n".join("| " + " | ".join(map(str, row)) + " |" for row in [header, ["---"] * len(header), *rows])


def blocks(data):
    http, mqtt = data["http"], data["mqtt"]
    manifests = data["manifests"]
    dataset = [[f"{label} grubu", f"`results/raw/{kind}/{m['batch']}/`, başlangıç {m['started_at']}"]
               for label, kind, m in (("HTTP", "http", manifests["http"]), ("MQTT", "mqtt", manifests["mqtt"]))]
    host = manifests["mqtt"]
    dataset += [["Ortam", f"{host['os']}, {host['kernel']}, Docker {host['docker_engine']}, Compose {host['compose']}"],
                ["Hipotez dosyası özeti", f"`{host['hypotheses_sha256'][:16]}…` (iki grupta "
                 + ("aynı" if host["hypotheses_sha256"] == manifests["http"]["hypotheses_sha256"] else "FARKLI") + ")"],
                ["Depodaki bütün gruplar", "; ".join(f"{k} {b['batch']} ({'tam' if b['complete'] else 'eksik'}, {b['runs']} koşu)"
                                                     for k, items in data["batches"].items() for b in items)]]

    groups = {}
    for row in data["netem"]:
        kind = "HTTP" if "-http-" in row["exp_id"] else "MQTT"
        groups.setdefault((kind, row["profile"], row["service"]), []).append(row)
    netem = []
    for (kind, profile, service), rows in sorted(groups.items()):
        def average(name):
            values = [float(r[name]) for r in rows if r[name]]
            return sum(values) / len(values) if values else None
        counted = [r for r in rows if r["packets"]]
        # tc "Sent" düşen paketleri içermez; giriş toplamı = gönderilen + düşen.
        dropped = sum(int(r["netem_dropped"]) for r in counted)
        offered = sum(int(r["packets"]) for r in counted) + dropped
        netem.append([kind, profile, service, len(rows), *(num(average(f"ping_{x}_ms"), 3) for x in ("before", "during", "after")),
                      offered or "—", f"{dropped} (%{num(100 * dropped / offered)})" if offered else "—"])

    hypotheses = []
    for name, item in data["hypotheses"].items():
        hypotheses += [[c["id"], c["text"], c["observed"].replace(".", ","), "sağlandı" if c["met"] else "**sağlanmadı**"]
                       for c in item["criteria"]]
        hypotheses.append([f"**{name}**", "", "", "**desteklendi**" if item["supported"] else "**desteklenmedi**"])

    return {
        "veri": table(["Alan", "Değer"], dataset),
        "netem": table(["Deney", "Profil", "Servis", "Koşu", "Ping önce (ms)", "Ping etkinken (ms)", "Ping sonra (ms)",
                        "netem'e giren paket", "netem'in düşürdüğü"], netem),
        "http_kosular": table(["Profil", "Tekrar", "Başarılı/İstek", "Timeout", "Diğer hata", "Medyan (ms)", "p95 (ms)", "En yüksek (ms)", "> 200 ms"],
                              [[r["profile"], r["repeat"], f"{r['success']}/{r['requests']}", r["timeouts"], r["other_failures"],
                                num(r["median_ms"]), num(r["p95_ms"]), num(r["max_ms"]), r["over_200ms"]] for r in data["http_runs"]]),
        "http_ozet": table(["Profil", "Başarı % ort. (min–maks)", "Medyan ms ort. (min–maks)", "p95 ms ort. (min–maks)", "300 istekte en yüksek (ms)", "> 200 ms"],
                           [[p, ranged(v["success_pct"]), ranged(v["median_ms"]), ranged(v["p95_ms"]), num(v["max_ms"]), v["over_200ms"]]
                            for p, v in http.items()]),
        "mqtt_kosular": table(["Profil", "QoS", "Tekrar", "sensor1", "sensor2", "Teslim %", "Yinelenen", "Medyan (ms)", "p95 (ms)", "En yüksek (ms)", "> 200 ms"],
                              [[r["profile"], r["qos"], r["repeat"], *(f"{r[s + '_unique']}/{r[s + '_produced']}" for s in ("sensor1", "sensor2")),
                                num(r["delivery_pct"]), r["duplicates"], num(r["median_ms"]), num(r["p95_ms"]), num(r["max_ms"]), r["over_200ms"]]
                               for r in data["mqtt_runs"]]),
        "mqtt_ozet": table(["Profil/QoS", "Teslim % ort. (min–maks)", "Yinelenen ort.", "Medyan ms ort. (min–maks)", "p95 ms ort. (min–maks)", "720 mesajda en yüksek (ms)", "> 200 ms"],
                           [[k, ranged(v["delivery_pct"]), num(v["duplicates"]["mean"]), ranged(v["median_ms"]), ranged(v["p95_ms"]),
                             num(v["max_ms"]), v["over_200ms"]] for k, v in mqtt.items()]),
        "hipotezler": table(["Ölçüt", "Koşul", "Gözlenen", "Karar"], hypotheses)}


def render(text, content):
    for name, body in content.items():
        pattern = re.compile(rf"(<!-- BEGIN:{name} -->\n).*?(<!-- END:{name} -->)", re.S)
        text, count = pattern.subn(lambda m: f"{m[1]}{body}\n{m[2]}", text)
        if count != 1:
            sys.exit(f"HATA: {DOC.name} içinde '{name}' bloğu tam bir kez bulunmalı ({count} bulundu)")
    return text


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--check", action="store_true")
    args = parser.parse_args()
    data = json.loads((ROOT / "results/summary/summary.json").read_text(encoding="utf-8"))
    current = DOC.read_text(encoding="utf-8")
    updated = render(current, blocks(data))
    if args.check:
        if updated != current:
            sys.exit(f"{DOC.name} veriyle uyuşmuyor; python3 scripts/report.py çalıştırın")
        print(f"{DOC.name} özet veriyle uyumlu")
    else:
        DOC.write_text(updated, encoding="utf-8")
        print(f"güncellendi: {DOC.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
