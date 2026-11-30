"""Recompute run-level checks from the saved five-second records without rerunning JuPedSim."""
import argparse
import json
import math
import sqlite3
from contextlib import closing
from pathlib import Path
import numpy as np

from contracts.venue import M1_OUT, Venue


def audit_tracks(path, people, timeline, gate_count):
    if not path.exists():
        return None, []
    violations, seen = [], set()
    row = np.dtype([("xy","<f4",2), ("state","u1"), ("gate","u1")])
    with closing(sqlite3.connect(path.resolve().as_uri()+"?mode=ro", uri=True)) as db:
        for t, blob in db.execute("SELECT t,positions FROM frames ORDER BY t"):
            seen.add(t)
            if len(blob) != people * row.itemsize:
                violations.append(f"Wrong spectator count in replay at {t}")
                continue
            points = np.frombuffer(blob, dtype=row)
            if (not np.isfinite(points["xy"]).all() or (points["gate"] >= gate_count).any()
                    or (points["state"] > 4).any()):
                violations.append(f"Invalid position, exit ID or movement state at {t}")
            if np.count_nonzero(points["state"] == 4) != timeline.get(t):
                violations.append(f"Replay exits disagree with the event log at {t}")
    if seen != set(timeline):
        violations.append("Missing or unexpected replay timestamps")
    return len(seen), violations


def audit(directory, venue):
    cfg = json.loads((directory / "config.json").read_text(encoding="utf-8"))
    summary = json.loads((directory / "result.json").read_text(encoding="utf-8"))
    people = summary["people"]
    exits, violations = {}, []
    exposed, followed = set(), set()
    closure_changes = closed_exits = 0
    max_error = 0.0
    worst_reading = None
    previous_messages = {}
    timeline = {0:0}
    last_t = 0
    with (directory / "observations.jsonl").open(encoding="utf-8") as stream:
        for i, line in enumerate(stream):
            row = json.loads(line)
            last_t = row["t_s"]
            timeline[last_t] = row["exited"]
            if last_t != (i + 1) * 5 or row["seq"] != i:
                violations.append(f"Nonconsecutive batch at {last_t}")
            if sum(row["true_counts"].values()) + row["exited"] != people:
                violations.append(f"Population imbalance at {last_t}")
            for z, density in row["measured_density"].items():
                actual_density = row["true_counts"][z] / venue.area[z]
                error = abs(actual_density - density)
                if error > max_error:
                    max_error = error
                    worst_reading = {"zone": z, "t_s": last_t, "truth": round(actual_density, 4), "estimate": density}
            for event in row["events"]:
                person = event["person"]
                if event["type"] == "exit":
                    if person in exits:
                        violations.append(f"Duplicate exit for {person}")
                    exits[person] = event["t_s"]
                    if event["gate"] == cfg["close_gate"] and event["t_s"] > cfg["close_at_s"]:
                        closed_exits += 1
                elif event["type"] == "display":
                    if previous_messages.get(event["display"]) != event["gate"]:
                        violations.append(f"Inactive display assignment at {event['t_s']}")
                    exposed.add(person)
                    if event["followed"]:
                        followed.add(person)
                elif event["type"] == "closure_reroute":
                    closure_changes += 1
            previous_messages = row["actuation"]["displays"]
            if len(exits) != row["exited"]:
                violations.append(f"Exit events disagree with cumulative count at {last_t}")
    rank = math.ceil(people * 0.9)
    t90 = sorted(exits.values())[rank - 1] if len(exits) >= rank else None
    if (t90, len(exits), len(exposed), len(followed)) != (
        summary["t90_s"], summary["exited"], summary["guided"], summary["followed"]
    ):
        violations.append("Event totals disagree with run summary")
    if closed_exits:
        violations.append(f"{closed_exits} exits after gate closure")
    if round(max_error,4) != summary.get("monitored_density_max_error"):
        violations.append("Peak monitored density error disagrees with the observations")
    if sum(summary["over_threshold_seconds_by_zone"].values()) != summary["over_threshold_zone_seconds"]:
        violations.append("Zone totals disagree with the reported over-limit exposure")
    samples, issues = audit_tracks(directory/"replay.sqlite",people,timeline,len(venue.gates))
    violations.extend(issues)
    return {"run": directory.name, "people": people, "t90_s": t90, "completed": summary["completed"],
            "exited": len(exits), "exposed": len(exposed), "followed": len(followed),
            "closure_reroutes": closure_changes, "exits_after_closure": closed_exits,
            "monitored_density_max_error": round(max_error, 4), "violations": violations,
            "worst_monitored_reading": worst_reading,
            "last_report_s": last_t, "verified_replay_frames": samples,
            "remaining_people": people-len(exits),
            "occupied_at_end": {z:n for z,n in row["true_counts"].items() if n} if last_t else {}}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("runs", nargs="+", type=Path)
    parser.add_argument("--venue", type=Path, default=M1_OUT)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    venue = Venue(args.venue)
    checks = [audit(directory, venue) for directory in args.runs]
    report = json.dumps(checks, indent=2)
    if args.out:
        args.out.write_text(report, encoding="utf-8")
    print(report)
    raise SystemExit(int(any(entry["violations"] for entry in checks)))

