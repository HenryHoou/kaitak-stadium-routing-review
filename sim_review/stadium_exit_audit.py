"""Measure first observed stadium or precinct exits in an unassisted replay."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import zlib

import numpy as np


def summarize(frames, releases, admissions, inside, deadline, target_percent, frame_interval_s=None):
    """Count an identity once, only after an observed admitted inside-to-outside passage."""
    releases = np.asarray(releases, dtype=float)
    admissions = np.asarray(admissions, dtype=float)
    n = releases.size
    if (not n or releases.ndim != 1 or admissions.shape != releases.shape
            or not np.isfinite(releases).all() or (releases < 0).any()
            or np.isneginf(admissions).any() or (admissions < releases).any()
            or not np.isfinite(deadline) or deadline < 0 or target_percent not in (80, 100)):
        raise ValueError("Invalid release, admission or deadline")
    if frame_interval_s is not None and (not np.isfinite(frame_interval_s) or frame_interval_s <= 0):
        raise ValueError("Invalid declared frame interval")
    required_80 = (4 * n + 4) // 5
    required = (target_percent * n + 99) // 100
    observed_inside = np.zeros(n, bool)
    observed_outside = np.zeros(n, bool)
    outside_now = np.zeros(n, bool)
    exited = np.zeros(n, bool)
    reentered = np.zeros(n, bool)
    reached_80 = reached_100 = None
    all_outside_now_s = None
    previous = None
    at_deadline = None
    curve = []

    def census(t, state):
        count = int(exited.sum())
        return dict(time_s=t, scheduled=int((releases <= t).sum()),
                    admitted=int((admissions <= t).sum()), observed_boundary_exits=count,
                    observed_boundary_exit_fraction=count / n,
                    observed_outside_without_inside_pair=int((observed_outside & ~exited).sum()),
                    currently_outside_after_observed_exit=int((exited & outside_now).sum()),
                    currently_inside_after_observed_exit=int((exited & ~outside_now).sum()),
                    ever_observed_reentry=int(reentered.sum()),
                    admitted_currently_outside=int(outside_now.sum()),
                    transport_arrivals=int((state == 3).sum()),
                    transport_arrivals_inside_boundary=int(((state == 3) & ~outside_now).sum()))

    for t, xyz, state in frames:
        if (not np.isfinite(t) or (previous is None and t != 0)
                or (previous is not None and t <= previous)):
            raise ValueError("Replay must start at zero and have strictly increasing timestamps")
        if previous is not None and frame_interval_s is not None and t - previous > frame_interval_s + 1e-6:
            raise ValueError("Replay gap exceeds its declared frame interval")
        if (xyz.shape != (n, 3) or state.shape != (n,) or not np.isfinite(xyz).all()
                or not np.isin(state, (0, 1, 3, 4)).all()):
            raise ValueError(f"Invalid replay frame at {t}")
        admitted = (state == 1) | (state == 3)
        if not np.array_equal(admitted, admissions <= t):
            raise ValueError(f"Admission timestamps and frame states disagree at {t}")
        outside_now.fill(False)
        candidates = np.flatnonzero(admitted)
        if len(candidates):
            inside_mask = inside(xyz[candidates, 0], xyz[candidates, 1])
            inside_ids = candidates[inside_mask]
            outside_ids = candidates[~inside_mask]
            # A metered stand admission may jump from a held seat to a concourse.
            # A seat position in state 0 cannot establish a walked crossing.
            outside_now[outside_ids] = True
            exited[outside_ids] = observed_inside[outside_ids]
            observed_outside[outside_ids] = True
            reentered[inside_ids] |= exited[inside_ids]
            observed_inside[inside_ids] = True
        count = np.count_nonzero(exited)
        if reached_80 is None and count >= required_80:
            reached_80 = t
        if reached_100 is None and count == n:
            reached_100 = t
        if all_outside_now_s is None and count == n and outside_now.all():
            all_outside_now_s = t
        if t % 60 == 0 or t == deadline:
            row = census(t, state)
            curve.append(row)
            if t == deadline:
                at_deadline = row
        previous = t

    if at_deadline is None:
        raise ValueError("Replay needs a frame at the requested deadline")
    if curve[-1]["time_s"] != previous:
        curve.append(census(previous, state))
    return dict(people=n, target_percent=target_percent, required=required, clock="scenario start at t=0",
                deadline=at_deadline, target_ever_crossed_by_deadline=at_deadline["observed_boundary_exits"] >= required,
                target_currently_outside_at_deadline=at_deadline["admitted_currently_outside"] >= required,
                target_outside_after_observed_exit_at_deadline=at_deadline["currently_outside_after_observed_exit"] >= required,
                earliest_target_population_scheduled_s=float(np.partition(releases, required - 1)[required - 1]),
                first_sample_at_80_percent_s=reached_80, first_sample_at_100_percent_s=reached_100,
                first_sample_all_simultaneously_outside_after_observed_exit_s=all_outside_now_s,
                last=curve[-1], samples=curve)


def read_frames(db, people):
    for t, positions, states in db.execute("SELECT t,positions,states FROM frames ORDER BY t"):
        xyz = np.frombuffer(zlib.decompress(positions), dtype="<f4").reshape(people, 3)
        state = np.frombuffer(zlib.decompress(states), dtype="u1")
        yield t, xyz, state


def audit(directory, boundary, deadline, target_percent):
    database = Path(directory) / "arrival-replay.sqlite"
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        meta = json.loads(db.execute("SELECT info FROM meta").fetchone()[0])
        if (meta.get("direction") != "outbound" or meta.get("relocation_enabled") is not False
                or meta.get("relocation_event_log_complete") is not True
                or db.execute("SELECT 1 FROM events WHERE kind='relocation' LIMIT 1").fetchone()):
            raise ValueError("An outbound replay with confirmed disabled relocation is required")
        model_scale = boundary.registration.get("model_units_per_metre")
        replay_scale = meta.get("model_units_per_metre")
        if (model_scale is not None and replay_scale is not None
                and not np.isclose(model_scale, replay_scale, rtol=1e-8, atol=0)):
            raise ValueError("Boundary and replay use different coordinate scales")
        records = db.execute("SELECT id,json_extract(info,'$.release_s'),json_extract(info,'$.admitted_s'),"
                             "json_type(info,'$.admitted_s') FROM people ORDER BY id").fetchall()
        if (len(records) != meta["people"]
                or any(i != row[0] or row[3] is None for i, row in enumerate(records))):
            raise ValueError("Invalid or incomplete replay population")
        result = summarize(read_frames(db, meta["people"]), [r[1] for r in records],
                           [r[2] for r in records], boundary.inside, deadline, target_percent,
                           meta.get("frame_interval_s"))
    return dict(boundary=boundary.registration, graph_registration_sha256=meta.get("graph_registration_sha256"),
                measure="First sampled outside position after an admitted inside observation. Outline counts "
                        "as inside. Sampling can miss brief exits and delays the observed time. No assisted "
                        "relocation. Scheduled, admitted and transport-arrived are independent milestones.",
                **result)


if __name__ == "__main__":
    from .stadium_boundary import load_precinct_boundary, load_stadium_boundary

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording_directory", type=Path)
    parser.add_argument("--boundary", choices=("stadium", "precinct"), required=True)
    parser.add_argument("--include-detached", action="store_true",
                        help="For precinct sensitivity, include every mapped venue component")
    parser.add_argument("--native-model", type=Path, help="Path to the course Native-model.json")
    parser.add_argument("--deadline", type=float, help="Simulation seconds, defaults to 900 for stadium or 2400 for precinct")
    parser.add_argument("--target-percent", type=int, choices=(80, 100),
                        help="Defaults to 80 for stadium or 100 for precinct")
    args = parser.parse_args()
    if args.boundary == "precinct":
        load, deadline, target = load_precinct_boundary, 2400., 100
    else:
        load, deadline, target = load_stadium_boundary, 900., 80
    if args.include_detached and args.boundary != "precinct":
        parser.error("--include-detached is only valid for the precinct boundary")
    kwargs = dict(include_detached=True) if args.include_detached else {}
    boundary = load(args.native_model, **kwargs) if args.native_model else load(**kwargs)
    report = audit(args.recording_directory, boundary, deadline if args.deadline is None else args.deadline,
                   target if args.target_percent is None else args.target_percent)
    print(json.dumps(report, allow_nan=False, indent=2))
