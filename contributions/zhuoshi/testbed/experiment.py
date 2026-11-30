"""Batch experiment for the roadmap v7.5 success criteria (section 6), in-process (no database needed).

  .venv/bin/python -m testbed.experiment            # full sweep -> testbed/results/
  .venv/bin/python -m testbed.experiment --quick    # one seed

Scenarios: gate D closes 120 s into egress. Arms: no guidance, and guidance with batch approval at
compliance p = 0.2 ... 0.8. Paired by seed (same crowd, same pre-movement times, same sensor noise)."""
import argparse
import csv
import json
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path

import numpy as np

from contracts.schemas import RunControl
from contracts.venue import DEFAULT_LAYOUT, Venue, list_presets, preset_dir
from m2_service.core import TwinSession
from testbed.runner import LocalLink, run_scenario
from testbed.criteria import compare_runs, all_seeds

OUT = Path(__file__).parent / "results"
GATE = "L2-W-G-D"
P_VALUES = (0.2, 0.35, 0.5, 0.65, 0.8)


def one(venue, label, seed, p, approval, close=GATE, backend="meso", records=None, max_duration_s=3600):
    cfg = RunControl(layout=venue.manifest.get("stage", {}).get("preset_id", DEFAULT_LAYOUT), backend=backend, p_follow=p, seed=seed, close_gate=close, approval=approval, label=label,
                     launch=False, max_duration_s=max_duration_s)
    rid = f"exp-{label}-s{seed}"
    if records:
        from testbed.offline import record_run
        return record_run(cfg, venue, records / rid)
    return run_scenario(cfg, LocalLink(TwinSession.from_config(venue, rid, cfg)), rid, venue)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--quick", action="store_true")
    ap.add_argument("--backend", choices=["meso", "jupedsim"], default="meso")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--venue", type=Path)
    group.add_argument("--layout", choices=list_presets(), default=DEFAULT_LAYOUT)
    ap.add_argument("--out", type=Path)
    ap.add_argument("--max-duration-s", type=int, default=3600)
    ap.add_argument("--workers", type=int, default=1, help="Number of independent scenario processes")
    ap.add_argument("--summarize-only", action="store_true", help="Rebuild summaries from complete JuPedSim records")
    args = ap.parse_args()
    OUT = args.out or (OUT if args.backend == "meso" else OUT.with_name("results-jupedsim"))
    if args.backend == "jupedsim" and OUT.exists() and not args.summarize_only:
        ap.error("Choose a new --out directory to preserve existing results")
    options = {"backend": args.backend, "max_duration_s": args.max_duration_s,
               "records": OUT if args.backend == "jupedsim" else None}
    seeds = (1,) if args.quick else (1, 2, 3, 4, 5)
    venue, rows = Venue(args.venue or preset_dir(args.layout)), []
    arms = [("open-no-guidance", 0.0, "none", None), ("closed-no-guidance", 0.0, "none", GATE),
            *((f"closed-guided-p{p:.2f}", p, "auto", GATE) for p in P_VALUES)]
    if args.workers < 1:
        ap.error("--workers must be positive")
    if args.summarize_only:
        if args.backend != "jupedsim":
            ap.error("--summarize-only requires recorded JuPedSim runs")
        rows = [json.loads((OUT/f"exp-{label}-s{seed}"/"result.json").read_text(encoding="utf-8"))
                for seed in seeds for label, *_ in arms]
    else:
        with ProcessPoolExecutor(args.workers) as pool:
            jobs = [pool.submit(one, venue, label, seed, p, approval, close, **options)
                    for seed in seeds for label, p, approval, close in arms]
            for job in as_completed(jobs):
                r = job.result()
                print(f"{r['label']} seed {r['seed']} done", flush=True)
            rows = [job.result() for job in jobs]
    OUT.mkdir(parents=True, exist_ok=True)
    keys = ["backend", "completed", "monitored_density_max_error", "label", "seed", "p_follow", "approval", "close_gate", "people", "exited", "t50_s", "t90_s", "t100_s", "over_threshold_zone_seconds",
            "peak_density", "peak_zone", "density_mae", "density_p95_error", "density_max_error", "blind_zone_mae", "blind_zone_max_error",
            "forecast_mae", "forecast_p95_error", "forecast_hits", "forecast_misses", "forecast_false_alarms", "guided", "followed",
            "true_compliance", "estimated_compliance"]
    with open(OUT / "runs.csv", "w", newline="") as f:
        w = csv.DictWriter(f, keys, extrasaction="ignore")
        w.writeheader()
        w.writerows(rows)
    labels = list(dict.fromkeys(r["label"] for r in rows))
    table = {}
    for lab in labels:
        rs = [r for r in rows if r["label"] == lab]
        def m(k):
            values = [r[k] for r in rs if r[k] is not None]
            if not values or (k in ("t90_s","t100_s") and len(values) < len(rs)):
                return None
            return float(np.mean(values))
        table[lab] = {k: m(k) for k in ("t90_s", "t100_s", "over_threshold_zone_seconds", "peak_density", "density_mae", "density_max_error",
                                        "blind_zone_mae", "blind_zone_max_error", "forecast_mae", "true_compliance", "estimated_compliance")}
        table[lab]["runs"] = len(rs)
    base = table["closed-no-guidance"]
    wins = {}
    for p in P_VALUES:                                   # criterion (c): guidance beats no guidance in every seed
        lab = f"closed-guided-p{p:.2f}"
        pairs = [(g, b) for g in rows if g["label"] == lab for b in rows if b["label"] == "closed-no-guidance" and b["seed"] == g["seed"]]
        wins[p] = all_seeds([compare_runs(g,b,venue) for g,b in pairs])
    summary = {"seeds": list(seeds), "scenario": f"{GATE} closed at 120 s", "by_arm": table,
               "backend": args.backend, "incomplete_runs": [r["run_id"] for r in rows if not r["completed"]],
               "criterion_a_density_error_max": max(r["monitored_density_max_error"] for r in rows),
               "criterion_b_guided_better_every_seed": wins,
               "criterion_c_lowest_effective_p": min((p for p, ok in wins.items() if ok), default=None)}
    json.dump(summary, open(OUT / "summary.json", "w"), indent=1)

    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    fig, ax = plt.subplots(1, 3, figsize=(15, 4.2))
    xs = list(P_VALUES)
    for a, key, title in ((ax[0], "t90_s", "T90: time for 90% to exit (s)"), (ax[1], "over_threshold_zone_seconds", "Zone-seconds above 2.2 persons/m²")):
        ys = [[np.nan if r[key] is None else r[key] for r in rows if r["label"] == f"closed-guided-p{p:.2f}"] for p in xs]
        a.plot(xs, [np.mean(y) for y in ys], "o-", c="#1f77b4", label="Gate D closed, guided")
        a.fill_between(xs, [min(y) for y in ys], [max(y) for y in ys], color="#1f77b4", alpha=0.15)
        if base[key] is not None:
            a.axhline(base[key], c="#d62728", ls="--", label="Gate D closed, no guidance")
        if table["open-no-guidance"][key] is not None:
            a.axhline(table["open-no-guidance"][key], c="#888", ls=":", label="All gates open, no guidance")
        a.set_xlabel("Compliance p")
        a.set_title(title)
        a.legend(fontsize=8)
    ax[2].plot(xs, xs, c="#888", ls=":")
    ax[2].plot(xs, [table[f"closed-guided-p{p:.2f}"]["estimated_compliance"] for p in xs], "o-", c="#2ca02c")
    ax[2].set_xlabel("True compliance in the testbed")
    ax[2].set_title("Compliance estimated by the twin from counting lines")
    fig.savefig(OUT / "summary.png", dpi=120, bbox_inches="tight")
    print(json.dumps(summary, indent=1))
