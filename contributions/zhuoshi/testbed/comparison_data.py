"""Export the paired runs and verification results for the dashboard chart."""
import argparse
import json
from pathlib import Path


def load_run(path):
    result = json.loads((path / "result.json").read_text(encoding="utf-8"))
    fields = ("people", "t90_s", "exited", "over_threshold_zone_seconds", "guided", "followed",
              "seed", "close_at_s", "close_gate", "p_follow", "approval", "sim_time_s")
    config = json.loads((path / "config.json").read_text(encoding="utf-8"))
    values = {k: {**config, **result}[k] for k in fields}
    with (path / "observations.jsonl").open(encoding="utf-8") as stream:
        values["series"] = [[r["t_s"], r["exited"], r["true_max_density"]] for r in map(json.loads, stream)]
    return values


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("directory", type=Path)
    p.add_argument("--sweep", type=Path, help="Audited scan_review JSON")
    args = p.parse_args()
    output = {"baseline": load_run(args.directory / "west-v1-baseline"),
              "guided": load_run(args.directory / "west-v1-guided"),
              "verification": json.loads((args.directory / "verification.json").read_text(encoding="utf-8"))}
    if args.sweep:
        review = json.loads(args.sweep.read_text(encoding="utf-8"))
        output["sweep"] = {k:review[k] for k in ("people","seeds","runs","arms","maximum_monitored_error",
                           "lowest_tested_p_passing_every_seed","unresolved_p")}
    target = Path(__file__).resolve().parents[1] / "m5_dashboard/public/run-comparison.json"
    target.write_text(json.dumps(output, separators=(",", ":")), encoding="utf-8")

