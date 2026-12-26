#!/usr/bin/env python3
"""Görev 6–7 analizi: ham HTTP/MQTT kayıtları → results/summary/ tabloları ve results/figures/ grafikleri.

  python3 scripts/analyze.py                       en yeni TAM deney gruplarını kullanır
  python3 scripts/analyze.py --http DİZİN --mqtt DİZİN
  python3 scripts/analyze.py --no-figures          yalnız tablolar (matplotlib gerekmez)

p95: sıralı n ölçümde ceil(0,95 × n) sırasındaki değer. Medyan: statistics.median.
"""
import argparse
import csv
import json
import math
import random
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROFILES, REPEATS, QOS = ("P0", "P1", "P2"), (1, 2, 3), (0, 1)
SENSORS = ("sensor1", "sensor2")
HTTP_COUNT, WARMUP_COUNT, MQTT_COUNT, TAIL_MS = 100, 10, 120, 200


def p95(values):
    ordered = sorted(values)
    return ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else None


def median(values):
    return statistics.median(values) if values else None


def spread(values):
    """Üç tekrarın ortalaması ve min–maks aralığı; değeri olmayan tekrar varsa sonuç da yoktur."""
    if not values or any(v is None for v in values):
        return {"mean": None, "min": None, "max": None}
    return {"mean": statistics.fmean(values), "min": min(values), "max": max(values)}


def read_csv(path):
    with Path(path).open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def http_run(rows):
    """Tek HTTP koşusu. Isınma satırları ayrılır, başarısız istekler paydada kalır."""
    measured = [r for r in rows if r["phase"] == "measure"]
    ok = [float(r["duration_ms"]) for r in measured if r["success"] == "true"]
    failed = [r for r in measured if r["success"] != "true"]
    timeouts = sum(r["timeout"] == "true" for r in failed)
    return {"exp_id": measured[0]["exp_id"], "profile": measured[0]["profile"],
            "repeat": int(measured[0]["repeat"]), "requests": len(measured), "success": len(ok),
            "timeouts": timeouts, "other_failures": len(failed) - timeouts,
            "success_pct": 100 * len(ok) / len(measured), "median_ms": median(ok), "p95_ms": p95(ok),
            "max_ms": max(ok, default=None), "over_200ms": sum(v > TAIL_MS for v in ok),
            "reconnects": sum(r["new_connection"] == "true" for r in measured)}, ok


def mqtt_run(sent, received):
    """Tek MQTT koşusu. Payda göndericinin ürettiği bütün mesajlardır; gecikme ilk teslimden hesaplanır."""
    produced = {(r["exp_id"], r["sensor_id"], r["seq"]) for r in sent}
    if len(produced) != len(sent):
        raise ValueError("gönderici kaydında yinelenen (deney, sensör, seq)")
    first = {}
    for row in received:
        key = (row["exp_id"], row["sensor_id"], int(row["seq"]))
        if key not in produced:
            raise ValueError(f"üretilmemiş mesaj alınmış: {key}")
        first.setdefault(key, row)
    latency = [float(r["latency_ms"]) for r in first.values()]
    head = sent[0]
    return {"exp_id": head["exp_id"], "profile": head["profile"], "qos": head["qos"], "repeat": head["repeat"],
            "produced": len(produced), "sender_failed": sum(r["status"] == "failed" for r in sent),
            "received_rows": len(received), "unique": len(first), "lost": len(produced) - len(first),
            "duplicates": len(received) - len(first), "delivery_pct": 100 * len(first) / len(produced),
            "median_ms": median(latency), "p95_ms": p95(latency), "max_ms": max(latency, default=None),
            "over_200ms": sum(v > TAIL_MS for v in latency)}, latency


def load_http(batch):
    runs = {}
    for path in sorted(Path(batch).glob("*-http-*.csv")):
        rows = read_csv(path)
        summary, durations = http_run(rows)
        summary["warmup"] = sum(r["phase"] == "warmup" for r in rows)
        runs[summary["profile"], summary["repeat"]] = (summary, durations)
    return runs


def load_mqtt(batch):
    runs = {}
    for path in sorted(Path(batch).glob("*_received.csv")):
        exp_id = path.name.removesuffix("_received.csv")
        sent = [json.loads(line) for sensor in SENSORS
                for line in (path.parent / f"{exp_id}_{sensor}.jsonl").read_text(encoding="utf-8").splitlines()]
        received = read_csv(path)
        summary, latency = mqtt_run(sent, received)
        for sensor in SENSORS:
            part, _ = mqtt_run([r for r in sent if r["sensor_id"] == sensor],
                               [r for r in received if r["sensor_id"] == sensor])
            summary.update({f"{sensor}_unique": part["unique"], f"{sensor}_produced": part["produced"]})
        runs[summary["profile"], summary["qos"], summary["repeat"]] = (summary, latency)
    return runs


def http_complete(runs):
    return (set(runs) == {(p, r) for p in PROFILES for r in REPEATS}
            and all(s["requests"] == HTTP_COUNT and s["warmup"] == WARMUP_COUNT for s, _ in runs.values()))


def mqtt_complete(runs):
    return (set(runs) == {(p, q, r) for p in PROFILES for q in QOS for r in REPEATS}
            and all(s[f"{x}_produced"] == MQTT_COUNT for s, _ in runs.values() for x in SENSORS))


def choose(kind, explicit, load, complete):
    """Seçilen grup ile depodaki bütün grupların listesini döndürür; seçilmeyenler gizlenmez."""
    listed, chosen = [], None
    for path in [Path(explicit)] if explicit else sorted((ROOT / "results/raw" / kind).glob("*/")):
        runs = load(path)
        listed.append({"batch": path.name, "complete": complete(runs), "runs": len(runs)})
        if complete(runs):
            chosen = path, runs
    if chosen is None:
        sys.exit(f"HATA: tam {kind} deney grubu yok ({'; '.join(map(str, listed)) or 'hiç kayıt yok'})")
    return *chosen, listed


def aggregate(runs, group_of, metrics):
    groups = {}
    for key in sorted(runs):
        groups.setdefault(group_of(key), []).append(runs[key][0])
    return {name: {m: spread([s[m] for s in items]) for m in metrics} |
            {"max_ms": max((s["max_ms"] for s in items if s["max_ms"] is not None), default=None),
             "over_200ms": sum(s["over_200ms"] for s in items)}
            for name, items in groups.items()}


def evaluate(http, mqtt, http_runs):
    """docs/deney-hipotezleri.md içindeki ölçütler. Hipotez yalnız bütün ölçütler sağlanırsa desteklenir."""
    def mean(table, key, metric):
        return table[key][metric]["mean"]

    h1a = mean(http, "P1", "median_ms") - mean(http, "P0", "median_ms")
    h1b = mean(http, "P2", "median_ms") - mean(http, "P1", "median_ms")
    h1c = mean(http, "P2", "p95_ms") - mean(http, "P1", "p95_ms")
    h1d = http["P2"]["max_ms"] - http["P1"]["max_ms"]
    worst = min(s["success_pct"] for s, _ in http_runs.values())
    d0, d1 = (mean(mqtt, f"P2/QoS{q}", "delivery_pct") for q in QOS)
    tail = {k: v["over_200ms"] for k, v in mqtt.items()}
    checks = {
        "H1": [("H1a", "P1 − P0 medyan farkı 45–60 ms", f"{h1a:.2f} ms", 45 <= h1a <= 60),
               ("H1b", "P2 ile P1 medyanlarının mutlak farkı < 10 ms", f"{h1b:+.2f} ms", abs(h1b) < 10),
               ("H1c", "P2 ile P1 p95 değerlerinin mutlak farkı < 10 ms", f"{h1c:+.2f} ms", abs(h1c) < 10),
               ("H1d", "P2 − P1 en yüksek süre farkı ≥ 150 ms", f"{h1d:+.2f} ms", h1d >= 150),
               ("H1e", "Bütün tekrarlarda başarı %100", f"en düşük %{worst:.2f}", worst == 100)],
        "H2": [("H2a", "P2 teslim oranı iki QoS'ta da ≥ %99", f"QoS 0: %{d0:.2f}, QoS 1: %{d1:.2f}", min(d0, d1) >= 99),
               ("H2b", "P2 teslim farkı (QoS 1 − QoS 0) < 0,5 puan", f"{d1 - d0:+.2f} puan", d1 - d0 < 0.5),
               ("H2c", "P2'de iki QoS'ta da > 200 ms mesaj var",
                f"QoS 0: {tail['P2/QoS0']}, QoS 1: {tail['P2/QoS1']} mesaj", min(tail["P2/QoS0"], tail["P2/QoS1"]) > 0),
               ("H2d", "P1'de > 200 ms mesaj yok",
                f"QoS 0: {tail['P1/QoS0']}, QoS 1: {tail['P1/QoS1']} mesaj", tail["P1/QoS0"] + tail["P1/QoS1"] == 0)]}
    return {name: {"supported": all(c[3] for c in items),
                   "criteria": [dict(zip(("id", "text", "observed", "met"), c)) for c in items]}
            for name, items in checks.items()}


def write_table(path, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, rows[0], lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: f"{v:.3f}" if isinstance(v, float) else v for k, v in row.items()})


def flat(table):
    return [{"group": name} | {f"{m}_{k}" if isinstance(v, dict) else m: x
                               for m, v in metrics.items()
                               for k, x in (v.items() if isinstance(v, dict) else [("", v)])}
            for name, metrics in table.items()]


BLUE, ORANGE = "#257de0", "#f47230"
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"
PROFILE_LABELS = ("P0\nek bozulma yok", "P1\n+50 ms çıkış", "P2\n+50 ms, %1 kayıp")


def figures(out, http_runs, mqtt_runs):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    plt.rcParams.update({"font.family": "DejaVu Sans", "font.size": 10, "text.color": INK,
                         "axes.edgecolor": GRID, "axes.labelcolor": MUTED, "xtick.color": INK, "ytick.color": MUTED,
                         "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
                         "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "axes.axisbelow": True,
                         "xtick.major.size": 0, "ytick.major.size": 0, "savefig.dpi": 160})

    def tr(value, digits=1):
        return f"{value:.{digits}f}".replace(".", ",")

    def save(fig, name, title, subtitle):
        fig.text(0.02, 0.965, title, fontsize=13, fontweight="bold", va="top")
        fig.text(0.02, 0.905, subtitle, fontsize=9, color=MUTED, va="top")
        fig.savefig(out / name, metadata={"Software": None})
        plt.close(fig)

    def bars(ax, series, digits, top):
        """series: [(ad, renk, {profil: üç tekrar değeri})]. Sütun ortalama, noktalar tekrarlar."""
        width = 0.26
        for i, (name, color, data) in enumerate(series):
            offset = (i - (len(series) - 1) / 2) * (width + 0.03)
            for x, profile in enumerate(PROFILES):
                values = data[profile]
                mean = statistics.fmean(values)
                ax.bar(x + offset, mean, width, color=color, label=name if x == 0 else None)
                ax.scatter([x + offset + d for d in (-0.06, 0, 0.06)], values, s=26, color=INK,
                           edgecolor="white", linewidth=1, zorder=3, clip_on=False,
                           label="tek tekrar" if x == 0 and i == len(series) - 1 else None)
                ax.annotate(tr(mean, digits), (x + offset, max(values)), (0, 7), textcoords="offset points",
                            ha="center", fontsize=9.5)
        ax.set_xticks(range(3), PROFILE_LABELS)
        ax.set_ylim(0, top)
        ax.set_xlim(-0.6, 2.6)
        ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=3, fontsize=9)

    def canvas(columns=1, width=7.2):
        fig, axes = plt.subplots(1, columns, figsize=(width, 4.6))
        fig.subplots_adjust(left=0.1, right=0.98, top=0.82, bottom=0.21, wspace=0.22)
        return fig, axes

    def http_values(metric):
        return {p: [http_runs[p, r][0][metric] for r in REPEATS] for p in PROFILES}

    def mqtt_series(metric):
        return [(f"QoS {q} (ortalama)", color, {p: [mqtt_runs[p, q, r][0][metric] for r in REPEATS] for p in PROFILES})
                for q, color in zip(QOS, (BLUE, ORANGE))]

    runs_note = "Sütun: üç tekrarın ortalaması, nokta: tek tekrar."
    data = http_values("p95_ms")
    fig, ax = canvas()
    bars(ax, [("ortalama", BLUE, data)], 1, 1.18 * max(map(max, data.values())))
    ax.set_ylabel("p95 toplam süre (ms)")
    save(fig, "http_p95.png", "HTTP p95 toplam süresi",
         f"HTTP/1.1, kalıcı bağlantı, tekrar başına 100 istek. {runs_note}")

    fig, ax = canvas()
    bars(ax, [("ortalama", BLUE, http_values("success_pct"))], 1, 112)
    ax.set_yticks(range(0, 101, 20))
    ax.set_ylabel("başarılı istek (%)")
    failed = sum(s["requests"] - s["success"] for s, _ in http_runs.values())
    timeouts = sum(s["timeouts"] for s, _ in http_runs.values())
    save(fig, "http_basari.png", "HTTP başarı oranı",
         f"900 istekte {failed} başarısız ({timeouts} timeout), timeout sınırı 5 s. {runs_note}")

    fig, ax = canvas()
    bars(ax, mqtt_series("delivery_pct"), 1, 112)
    ax.set_yticks(range(0, 101, 20))
    ax.set_ylabel("benzersiz teslim (%)")
    lost, dup = (sum(s[k] for s, _ in mqtt_runs.values()) for k in ("lost", "duplicates"))
    save(fig, "mqtt_teslim.png", "MQTT benzersiz teslim oranı",
         f"{len(mqtt_runs)} koşu × 240 mesaj; {lost} kayıp, {dup} yinelenen. {runs_note}")

    series = mqtt_series("p95_ms")
    fig, ax = canvas()
    bars(ax, series, 1, 1.18 * max(max(v) for _, _, d in series for v in d.values()))
    ax.set_ylabel("p95 gecikme (ms)")
    save(fig, "mqtt_p95.png", "MQTT p95 gecikmesi (alım − gönderim)", f"Koşu başına 240 mesaj. {runs_note}")

    # Yatay titreşim yalnız noktaları ayırır; sabit tohum grafiği yeniden üretilebilir tutar.
    rng = random.Random(1)
    fig, axes = canvas(2, 9.4)
    fig.subplots_adjust(top=0.79)
    panels = [(axes[0], "HTTP isteği (profil başına 300)", [(None, BLUE, 0, lambda p: [
                  v for r in REPEATS for v in http_runs[p, r][1]])]),
              (axes[1], "MQTT mesajı (profil ve QoS başına 720)", [(f"QoS {q}", c, d, lambda p, q=q: [
                  v for r in REPEATS for v in mqtt_runs[p, q, r][1]]) for q, c, d in ((0, BLUE, -0.2), (1, ORANGE, 0.2))])]
    for ax, title, groups in panels:
        spread_x = 0.28 if len(groups) == 1 else 0.15
        for name, color, offset, values_of in groups:
            for x, profile in enumerate(PROFILES):
                values = values_of(profile)
                ax.scatter([x + offset + rng.uniform(-spread_x, spread_x) for _ in values], values, s=11, alpha=0.55,
                           color=color, linewidth=0, label=name if x == 0 else None)
                ax.annotate(str(sum(v > TAIL_MS for v in values)), (x + offset, 560), ha="center", fontsize=9.5)
        ax.axhline(TAIL_MS, color=MUTED, linewidth=1.5, linestyle=(0, (4, 2.7)))
        ax.set_yscale("log")
        ax.set_ylim(0.2, 1000)
        ax.set_yticks([1, 10, 100, 200, 1000], ["1", "10", "100", "200", "1000"])
        ax.minorticks_off()
        ax.set_xticks(range(3), PROFILE_LABELS)
        ax.set_xlim(-0.62, 2.6)
        ax.set_title(title, fontsize=10, loc="left", color=INK)
        if len(groups) > 1:
            ax.legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, -0.16), ncol=2, fontsize=9, markerscale=2)
    axes[0].set_ylabel("gecikme (ms, logaritmik)")
    save(fig, "gecikme_dagilimi.png", "Her nokta bir istek veya mesaj: kayıp, dağılımın kuyruğunda görünür",
         "Üç tekrarın tamamı. Kesik çizgi 200 ms; çizginin üstündeki sayı, bu sınırı aşan istek veya mesaj sayısıdır.")


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--http")
    parser.add_argument("--mqtt")
    parser.add_argument("--out", default=ROOT / "results", type=Path)
    parser.add_argument("--no-figures", action="store_true")
    args = parser.parse_args(argv)
    http_dir, http_runs, http_batches = choose("http", args.http, load_http, http_complete)
    mqtt_dir, mqtt_runs, mqtt_batches = choose("mqtt", args.mqtt, load_mqtt, mqtt_complete)
    http = aggregate(http_runs, lambda k: k[0], ("success_pct", "median_ms", "p95_ms"))
    mqtt = aggregate(mqtt_runs, lambda k: f"{k[0]}/QoS{k[1]}", ("delivery_pct", "duplicates", "median_ms", "p95_ms"))
    netem = read_csv(http_dir / "netem.csv") + read_csv(mqtt_dir / "netem.csv")

    summary_dir, figure_dir = args.out / "summary", args.out / "figures"
    summary_dir.mkdir(parents=True, exist_ok=True)
    figure_dir.mkdir(parents=True, exist_ok=True)
    write_table(summary_dir / "http_runs.csv", [http_runs[k][0] for k in sorted(http_runs)])
    write_table(summary_dir / "http_summary.csv", flat(http))
    write_table(summary_dir / "mqtt_runs.csv", [mqtt_runs[k][0] for k in sorted(mqtt_runs)])
    write_table(summary_dir / "mqtt_summary.csv", flat(mqtt))
    write_table(summary_dir / "netem.csv", netem)
    result = {"http_batch": http_dir.name, "mqtt_batch": mqtt_dir.name,
              "batches": {"http": http_batches, "mqtt": mqtt_batches},
              "http_runs": [http_runs[k][0] for k in sorted(http_runs)], "http": http,
              "mqtt_runs": [mqtt_runs[k][0] for k in sorted(mqtt_runs)], "mqtt": mqtt,
              "netem": netem, "hypotheses": evaluate(http, mqtt, http_runs),
              "manifests": {k: json.loads((d / "manifest.json").read_text(encoding="utf-8"))
                            for k, d in (("http", http_dir), ("mqtt", mqtt_dir))}}
    (summary_dir / "summary.json").write_text(json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if not args.no_figures:
        figures(figure_dir, http_runs, mqtt_runs)
    print(f"HTTP grubu {http_dir.name}, MQTT grubu {mqtt_dir.name} → {summary_dir}")
    for name, item in result["hypotheses"].items():
        print(name, "desteklendi" if item["supported"] else "desteklenmedi")
        for c in item["criteria"]:
            print(f"  [{'+' if c['met'] else '-'}] {c['id']} {c['text']}: {c['observed']}")


if __name__ == "__main__":
    main()
