#!/usr/bin/env python3
"""Görev 8 analizi: failover ham verileri → results/summary/ tabloları ve results/figures/failover_timeline.png.

  python3 scripts/analyze_failover.py                   en yeni TAM (3 tekrarlı) failover grubunu işler
  python3 scripts/analyze_failover.py --input DİZİN
  python3 scripts/analyze_failover.py --no-figures      yalnız CSV/JSON (matplotlib gerekmez)

p95: sıralı n ölçümde ceil(0,95 × n) sırasındaki değer. Medyan: statistics.median.
"""
import argparse
import csv
import json
import math
import statistics
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REPEATS = (1, 2, 3)

BLUE, ORANGE, RED = "#257de0", "#f47230", "#d62728"
INK, MUTED, GRID = "#191919", "#666666", "#e6e6e6"


def p95(values):
    ordered = sorted(values)
    return ordered[math.ceil(0.95 * len(ordered)) - 1] if ordered else None


def median(values):
    return statistics.median(values) if values else None


def spread(values):
    """Tekrarların ortalaması ve min–maks aralığı; eksik değer varsa None döner."""
    if not values or any(v is None for v in values):
        return {"mean": None, "min": None, "max": None}
    return {"mean": statistics.fmean(values), "min": min(values), "max": max(values)}


def read_csv(path):
    with Path(path).open(newline="", encoding="utf-8") as file:
        return list(csv.DictReader(file))


def classify_phase(started_at, events):
    if started_at < events["stop_cmd_at"]:
        return "pre_outage"
    if started_at < events["start_cmd_at"]:
        return "outage"
    return "recovery"


def summarize_phase(rows):
    total = len(rows)
    ok_rows = [r for r in rows if r["success"] == "true"]
    failed = [r for r in rows if r["success"] != "true"]
    durations = [float(r["duration_ms"]) for r in ok_rows]
    return {
        "requests": total,
        "success": len(ok_rows),
        "failures": len(failed),
        "timeouts": sum(r["timeout"] == "true" for r in failed),
        "success_pct": (100 * len(ok_rows) / total) if total else None,
        "app1": sum(r["instance"] == "app1" for r in ok_rows),
        "app2": sum(r["instance"] == "app2" for r in ok_rows),
        "median_ms": median(durations),
        "p95_ms": p95(durations),
        "max_ms": max(durations, default=None),
    }


def analyze_run(rows, events):
    """Tek failover tekrarını normal / kesinti / toparlanma dönemlerine ayırıp özetler."""
    if not rows:
        raise ValueError("failover CSV boş")
    buckets = {"pre_outage": [], "outage": [], "recovery": []}
    for row in rows:
        phase = classify_phase(float(row["started_at"]), events)
        buckets[phase].append(row)

    total = summarize_phase(rows)
    pre = summarize_phase(buckets["pre_outage"])
    outage = summarize_phase(buckets["outage"])
    rec = summarize_phase(buckets["recovery"])

    stop_cmd_at = float(events["stop_cmd_at"])
    stop_done_at = float(events["stop_done_at"])
    start_cmd_at = float(events["start_cmd_at"])
    start_done_at = float(events["start_done_at"])

    # Kesinti tamamlandıktan sonra app1'den yanıt gelmemeli.
    outage_app1_after_stop = sum(
        1 for r in buckets["outage"]
        if r["success"] == "true" and r["instance"] == "app1" and float(r["started_at"]) >= stop_done_at
    )
    first_app2_after_stop = next(
        (float(r["started_at"]) - stop_cmd_at for r in buckets["outage"]
         if r["success"] == "true" and r["instance"] == "app2"),
        None,
    )
    first_app1_return = next(
        (float(r["started_at"]) for r in buckets["recovery"]
         if r["success"] == "true" and r["instance"] == "app1"),
        None,
    )
    recovery_time_s = (first_app1_return - start_cmd_at) if first_app1_return is not None else None
    recovery_from_start_done_s = (
        max(0.0, first_app1_return - start_done_at) if first_app1_return is not None else None
    )

    summary = {
        "exp_id": events["exp_id"],
        "repeat": int(events["repeat"]),
        "total_requests": total["requests"],
        "total_success": total["success"],
        "total_failures": total["failures"],
        "total_timeouts": total["timeouts"],
        "success_pct": total["success_pct"],
        "pre_requests": pre["requests"],
        "pre_success_pct": pre["success_pct"],
        "pre_app1": pre["app1"],
        "pre_app2": pre["app2"],
        "pre_median_ms": pre["median_ms"],
        "pre_p95_ms": pre["p95_ms"],
        "outage_requests": outage["requests"],
        "outage_success_pct": outage["success_pct"],
        "outage_failures": outage["failures"],
        "outage_timeouts": outage["timeouts"],
        "outage_app1_after_stop": outage_app1_after_stop,
        "outage_app2": outage["app2"],
        "outage_median_ms": outage["median_ms"],
        "outage_p95_ms": outage["p95_ms"],
        "outage_max_ms": outage["max_ms"],
        "first_app2_after_stop_s": first_app2_after_stop,
        "recovery_requests": rec["requests"],
        "recovery_success_pct": rec["success_pct"],
        "recovery_failures": rec["failures"],
        "recovery_app1": rec["app1"],
        "recovery_app2": rec["app2"],
        "recovery_median_ms": rec["median_ms"],
        "recovery_p95_ms": rec["p95_ms"],
        "recovery_time_s": recovery_time_s,
        "recovery_from_start_done_s": recovery_from_start_done_s,
        "app1_returned": first_app1_return is not None,
    }
    return summary, rows, events


def load_batch(batch_dir):
    runs = {}
    for event_path in sorted(Path(batch_dir).glob("*_events.json")):
        events = json.loads(event_path.read_text(encoding="utf-8"))
        csv_path = event_path.with_name(f"{events['exp_id']}.csv")
        rows = read_csv(csv_path)
        summary, rows, events = analyze_run(rows, events)
        runs[summary["repeat"]] = (summary, rows, events)
    return runs


def is_complete(runs):
    return set(runs) == set(REPEATS) and all(s["total_requests"] >= 60 for s, _, _ in runs.values())


def choose_batch(explicit, allow_partial=False):
    listed, chosen = [], None
    candidates = [Path(explicit)] if explicit else sorted((ROOT / "results/raw/failover").glob("*/"))
    for path in candidates:
        runs = load_batch(path)
        complete = is_complete(runs)
        listed.append({"batch": path.name, "complete": complete, "runs": len(runs)})
        if complete or (allow_partial and runs):
            chosen = path, runs
    if chosen is None:
        sys.exit(f"HATA: uygun failover deney grubu yok ({'; '.join(map(str, listed)) or 'hiç kayıt yok'})")
    return *chosen, listed


def aggregate(runs):
    items = [runs[r][0] for r in sorted(runs)]
    metrics = (
        "success_pct", "total_failures", "pre_median_ms", "pre_p95_ms",
        "outage_success_pct", "outage_failures", "outage_median_ms", "outage_p95_ms", "outage_max_ms",
        "first_app2_after_stop_s", "recovery_success_pct", "recovery_failures",
        "recovery_median_ms", "recovery_p95_ms", "recovery_time_s", "recovery_from_start_done_s",
    )
    agg = {m: spread([item[m] for item in items]) for m in metrics}
    agg["total_requests"] = sum(item["total_requests"] for item in items)
    agg["total_failures_sum"] = sum(item["total_failures"] for item in items)
    agg["outage_app1_after_stop_sum"] = sum(item["outage_app1_after_stop"] for item in items)
    agg["all_app1_returned"] = all(item["app1_returned"] for item in items)
    return agg


def write_csv(path, rows):
    with path.open("w", newline="", encoding="utf-8") as file:
        writer = csv.DictWriter(file, list(rows[0].keys()), lineterminator="\n")
        writer.writeheader()
        for row in rows:
            writer.writerow({k: f"{v:.3f}" if isinstance(v, float) else ("" if v is None else v)
                             for k, v in row.items()})


def draw_timeline(out_path, runs):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    plt.rcParams.update({
        "font.family": "DejaVu Sans", "font.size": 9.5, "text.color": INK,
        "axes.edgecolor": GRID, "axes.labelcolor": MUTED, "xtick.color": INK, "ytick.color": MUTED,
        "axes.spines.top": False, "axes.spines.right": False, "axes.spines.left": False,
        "axes.grid": True, "axes.grid.axis": "y", "grid.color": GRID, "axes.axisbelow": True,
        "savefig.dpi": 160,
    })

    ordered = sorted(runs)
    fig, axes = plt.subplots(len(ordered), 1, figsize=(9.2, 2.5 * len(ordered) + 1.2), sharex=True)
    if len(ordered) == 1:
        axes = [axes]
    fig.subplots_adjust(left=0.09, right=0.98, top=0.84, bottom=0.14, hspace=0.35)

    for idx, r in enumerate(ordered):
        ax = axes[idx]
        summary, rows, events = runs[r]
        t0 = float(events["run_start_at"])
        stop_t = float(events["stop_cmd_at"]) - t0
        start_t = float(events["start_cmd_at"]) - t0

        a1_x, a1_y, a2_x, a2_y, err_x, err_y = [], [], [], [], [], []
        for row in rows:
            t = float(row["started_at"]) - t0
            dur = float(row["duration_ms"])
            if row["success"] != "true":
                err_x.append(t)
                err_y.append(dur)
            elif row["instance"] == "app1":
                a1_x.append(t)
                a1_y.append(dur)
            else:
                a2_x.append(t)
                a2_y.append(dur)

        ax.axvspan(stop_t, start_t, color="#fce8e6", alpha=0.65, zorder=0,
                   label="app1 kapalı aralığı" if idx == 0 else None)
        ax.axvline(stop_t, color=RED, linestyle="--", linewidth=1.1, zorder=1)
        ax.axvline(start_t, color="#2e7d32", linestyle="--", linewidth=1.1, zorder=1)

        if a1_x:
            ax.scatter(a1_x, a1_y, s=22, color=BLUE, zorder=3, label="app1 (200 OK)" if idx == 0 else None)
        if a2_x:
            ax.scatter(a2_x, a2_y, s=22, color=ORANGE, zorder=3, label="app2 (200 OK)" if idx == 0 else None)
        if err_x:
            ax.scatter(err_x, err_y, s=36, marker="x", color=RED, linewidth=1.5, zorder=4,
                       label="hata / timeout" if idx == 0 else None)

        rec = summary["recovery_time_s"]
        rec_txt = f"app1 dönüş: +{rec:.2f} s".replace(".", ",") if rec is not None else "app1 dönmedi"
        ax.set_title(
            f"Tekrar {r} — toplam {summary['total_success']}/{summary['total_requests']} başarılı, "
            f"kesinti hata: {summary['outage_failures']}, {rec_txt}",
            fontsize=9.5, loc="left", color=INK,
        )
        ax.set_ylabel("süre (ms)")
        ymax = max(a1_y + a2_y + err_y + [10.0]) * 1.25
        ax.set_ylim(0, ymax)

    axes[-1].set_xlabel("deney başlangıcından geçen süre (s)")
    axes[0].legend(frameon=False, loc="upper center", bbox_to_anchor=(0.5, 1.38), ncol=4, fontsize=9)
    fig.text(0.02, 0.97, "app1 kesinti ve toparlanma (failover) zaman çizelgesi",
             fontsize=13, fontweight="bold", va="top")
    fig.text(0.02, 0.92, "1 Hz HTTPS GET /ping; kırmızı çizgi: stop app1, yeşil çizgi: start app1.",
             fontsize=9, color=MUTED, va="top")
    fig.savefig(out_path, metadata={"Software": None})
    plt.close(fig)


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", help="ham failover batch dizini")
    parser.add_argument("--out", default=ROOT / "results", type=Path)
    parser.add_argument("--no-figures", action="store_true")
    parser.add_argument("--allow-partial", action="store_true", help="3 tekrardan az demo koşularını da işle")
    args = parser.parse_args(argv)

    batch_dir, runs, batches = choose_batch(args.input, allow_partial=args.allow_partial)
    agg = aggregate(runs)
    manifest_path = batch_dir / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8")) if manifest_path.exists() else {}

    summary_dir, figure_dir = args.out / "summary", args.out / "figures"
    summary_dir.mkdir(parents=True, exist_ok=True)
    figure_dir.mkdir(parents=True, exist_ok=True)

    run_rows = [runs[r][0] for r in sorted(runs)]
    write_csv(summary_dir / "failover_runs.csv", run_rows)
    flat_summary = [
        {"metric": k, "mean": v["mean"], "min": v["min"], "max": v["max"]}
        if isinstance(v, dict) else {"metric": k, "mean": v, "min": "", "max": ""}
        for k, v in agg.items()
    ]
    write_csv(summary_dir / "failover_summary.csv", flat_summary)

    result = {
        "batch": batch_dir.name,
        "batches": batches,
        "runs": run_rows,
        "summary": agg,
        "manifest": manifest,
    }
    (summary_dir / "failover_summary.json").write_text(
        json.dumps(result, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    if not args.no_figures:
        draw_timeline(figure_dir / "failover_timeline.png", runs)

    rec = agg["recovery_time_s"]
    rec_str = f"{rec['mean']:.2f} s ({rec['min']:.2f}–{rec['max']:.2f} s)" if rec["mean"] is not None else "yok"
    print(f"Failover grubu {batch_dir.name} ({len(runs)} tekrar) → {summary_dir}")
    print(f"  Toplam istek: {agg['total_requests']}, başarısız: {agg['total_failures_sum']}, "
          f"app1 toparlanma: {rec_str}")


if __name__ == "__main__":
    main()
