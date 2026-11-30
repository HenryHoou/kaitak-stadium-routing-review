"""Check an M1 handoff and any matching microscopic runs against the full-stadium scope."""
import argparse
import hashlib
import json
from collections import Counter
from pathlib import Path
import shapely

from contracts.venue import M1_OUT, Venue
from testbed.audit import audit
from testbed.calibration import read_calibration
from testbed.micro_layout import MicroLayout


def inspect(venue, runs=()):
    m = venue.manifest
    layout = MicroLayout(venue)
    dist, _ = venue.routes()
    levels = Counter()
    routes = {}
    connectors = {}
    invalid_crossings = []
    misaligned_links = []
    for z, data in venue.zones.items():
        levels[data["level"]] += len(layout.spawns.get(z, ()))
        if data["capacity"]:
            routes[z] = sorted(dist[z])
    for edge in venue.edges:
        a, b = (venue.zones[edge[k]] for k in ("from", "to"))
        if a["level"] == b["level"]:
            continue
        pair = {a["level"], b["level"]}
        declared = [z["id"] for z in (a,b) if pair <= set(z.get("connects_levels", []))]
        if declared:
            connectors[edge["line_id"]] = {"from": a["level"], "to": b["level"], "zones": declared}
            mid = shapely.Point(layout.midpoints[edge["line_id"]])
            if any(layout.zone_shapes[z["id"]].distance(mid) > 0.3 for z in (a,b)):
                misaligned_links.append(edge["line_id"])
        else:
            invalid_crossings.append(edge["line_id"])
    missed = {z: gates for z, gates in routes.items() if len(gates) < 2}
    components = shapely.get_parts(layout.spawn_space)
    physical_gates = [{g for g,exit_area in layout.exits.items() if part.intersection(exit_area).area > 0}
                      for part in components]
    stranded = {}
    for z, seats in layout.spawns.items():
        if not seats:
            continue
        points = shapely.points([layout.spawn_point(z,xy) for xy in seats])
        viable = [part for part,gates in zip(components,physical_gates) if len(gates.intersection(dist[z])) >= 2]
        # Nearest points on the clearance boundary may be a few ULPs outside it.
        # A sub-grid buffer rounds to zero on M1's millimetre precision grid.
        count = len(points) - int(shapely.dwithin(shapely.union_all(viable), points, 1e-8).sum())
        if count:
            stranded[z] = count
    scope = m["scope"]
    linked = set()
    pending = [next(iter(levels))] if levels else []
    while pending:
        level = pending.pop()
        if level in linked:
            continue
        linked.add(level)
        for edge in connectors.values():
            if level in (edge["from"],edge["to"]):
                pending.extend({edge["from"],edge["to"]} - linked)
    checks = {"five_modelled_levels": len(levels) == 5 and set(levels) == set(scope["levels"]),
              "45000_spawn_points": sum(levels.values()) == scope["capacity"] == 45000,
              "official_ids": str(m["status"]).lower() in ("official", "final", "confirmed"),
              "reachable_with_any_single_exit_closed": bool(routes) and not missed and not stranded,
              "declared_cross_level_links": bool(connectors) and not (invalid_crossings or misaligned_links) and linked == set(levels)}
    profile = read_calibration(venue)
    review = {"source": profile["source"] if profile else None,
              "measured_speed_samples": len(profile.get("free_speed_m_s", [])) if profile else 0,
              "measured_delay_samples": len(profile.get("start_delay_s", [])) if profile else 0,
              "width_comparison": {}}
    if profile:
        for edge in venue.edges:
            lid = edge["line_id"]
            if lid in profile.get("clear_width_m", {}):
                review["width_comparison"][lid] = {"survey_m":profile["clear_width_m"][lid],
                                                   "model_m":edge["width_m"]}
    evidence = []
    for directory in runs:
        result = json.loads((directory/"result.json").read_text(encoding="utf-8"))
        hashes = result.get("input_sha256", {})
        if result["backend"] != "jupedsim" or "venue_manifest.json" not in hashes or any(
                hashlib.sha256((venue.out_dir / name).read_bytes()).hexdigest() != expected
                for name, expected in hashes.items()):
            raise ValueError(f"Run inputs differ from the supplied venue: {directory.name}")
        entry = audit(directory, venue)
        crossings = {lid:[0,0] for lid in connectors if lid in venue.counting_lines}
        with (directory/"observations.jsonl").open(encoding="utf-8") as stream:
            for line in stream:
                for reading in json.loads(line)["line_counts"]:
                    totals = crossings.get(reading["line_id"])
                    if totals is not None:
                        totals[0] += reading["forward"]
                        totals[1] += reading["backward"]
        entry["cross_level_counts_forward_backward"] = crossings
        entry["wall_s"] = result["elapsed_wall_s"]
        entry["simulated_s_per_wall_s"] = round(result["sim_time_s"]/entry["wall_s"], 3)
        evidence.append(entry)
    run_checks = bool(evidence) and all(r["completed"] and r["people"] == scope["capacity"]
                                        and not r["violations"] for r in evidence)
    return {"manifest_status": m["status"], "population_by_level": dict(levels), "checks": checks,
            "cross_level_boundaries": connectors, "unmarked_crossings": invalid_crossings,
            "misaligned_cross_level_lines": misaligned_links, "walkable_components_at_agent_clearance":len(components),
            "origins_failing_single_exit_closure": missed, "seats_without_two_geometric_routes":stranded,
            "field_calibration":review,
            "run_audits": evidence, "all_people_accounted_and_exited": run_checks,
            "full_scope_passed": all(checks.values()) and run_checks}


if __name__ == "__main__":
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--venue", type=Path, default=M1_OUT)
    p.add_argument("--out", type=Path)
    p.add_argument("runs", type=Path, nargs="*")
    args = p.parse_args()
    result = inspect(Venue(args.venue), args.runs)
    report = json.dumps(result, indent=2)
    if args.out:
        args.out.write_text(report, encoding="utf-8")
    print(report)
    raise SystemExit(0 if result["full_scope_passed"] else 1)
