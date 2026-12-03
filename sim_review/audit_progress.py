"""Summarise sampled movement time, excluding releases, arrivals and assisted jumps."""
import argparse
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import zlib

import numpy as np


def relocation_times(db, directory, meta, expected):
    if meta.get("relocation_event_log_complete"):
        if meta.get("relocation_event_timing") != "after_frame_at_same_time":
            raise ValueError("Unknown frame/event ordering")
        rows = db.execute("SELECT t,person FROM events WHERE kind='relocation' ORDER BY t")
        entries = np.asarray(rows.fetchall(), dtype=np.float64).reshape(-1, 2)
        times, ids = entries[:, 0], entries[:, 1].astype(np.int64)
        source = "sqlite"
    elif (directory / "relocations.npz").is_file():
        with np.load(directory / "relocations.npz", allow_pickle=False) as data:
            times, ids = data["time_s"], data["person"]
        if times.ndim != 1 or ids.shape != times.shape or ids.dtype.kind not in "iu":
            raise ValueError("Invalid relocation sidecar arrays")
        order = np.argsort(times, kind="stable")
        times, ids = times[order], ids[order]
        source = "relocations.npz"
    else:
        raise ValueError("A complete relocation log or the matching relocations.npz is required")
    if len(times) != len(ids) or (expected is not None and len(times) != expected):
        raise ValueError("Relocation log and result disagree")
    if not np.all(np.isfinite(times)) or np.any((ids < 0) | (ids >= meta["people"])):
        raise ValueError("Invalid person or time in relocation log")
    return times, ids, source


def audit(directory, until=None):
    if until is not None and (not np.isfinite(until) or until < 0):
        raise ValueError("The observation limit must be finite and nonnegative")
    database = directory / "arrival-replay.sqlite"
    result = json.loads((directory / "result.json").read_bytes())
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        meta = json.loads(db.execute("SELECT info FROM meta").fetchone()[0])
        n = meta["people"]
        times, ids, source = relocation_times(db, directory, meta, result.get("assisted_recoveries"))
        limits = (0.05, 0.10, 0.20)
        slow = np.zeros(len(limits))
        per_person = np.zeros(n)
        eligible = unfiltered = stationary = 0.
        previous = None
        frames = 0
        end_t = db.execute("SELECT max(t) FROM frames").fetchone()[0]
        cutoff = end_t if until is None else until
        for t, positions, states in db.execute(
                "SELECT t,positions,states FROM frames WHERE t<=? ORDER BY t", (cutoff,)):
            xyz = np.frombuffer(zlib.decompress(positions), dtype="<f4").reshape(n, 3)
            state = np.frombuffer(zlib.decompress(states), dtype="u1")
            if len(state) != n or not np.isfinite(xyz).all() or not np.isin(state, (0, 1, 3, 4)).all():
                raise ValueError(f"Invalid full-precinct frame at {t}")
            if previous is not None:
                prev_t, prev_xyz, prev_state = previous
                dt = t - prev_t
                if dt <= 0 or not np.isfinite(dt):
                    raise ValueError("Invalid sampling interval")
                mask = (prev_state == 1) & (state == 1)
                unfiltered += dt * np.count_nonzero(mask)
                # The runner records the frame at t before applying any relocations at t.
                left, right = np.searchsorted(times, (prev_t, t), side="left")
                mask[ids[left:right]] = False
                people = np.flatnonzero(mask)
                delta = xyz[people].astype(np.float64) - prev_xyz[people]
                net_speed = np.linalg.norm(delta, axis=1) / dt
                eligible += dt * len(people)
                stationary += dt * np.count_nonzero(net_speed == 0)
                for index, limit in enumerate(limits):
                    slow[index] += dt * np.count_nonzero(net_speed < limit)
                per_person[people[net_speed < .10]] += dt
            else:
                first_t = t
            previous = t, xyz, state
            frames += 1
        if previous is None:
            raise ValueError("Replay has no frames")
        if len(times) and (times[0] < first_t or times[-1] >= end_t):
            raise ValueError("Relocations outside the observed movement intervals")
    return dict(people=n, frames=frames, first_s=first_t, last_s=previous[0],
                relocation_log=source, relocation_events=int(np.searchsorted(times, previous[0])),
                active_at_both_ends_person_s=unfiltered,
                excluded_relocation_person_s=unfiltered-eligible, eligible_person_s=eligible,
                identical_endpoint_fraction=stationary/eligible if eligible else None,
                net_speed_below_fraction={str(v): float(s)/eligible if eligible else None
                                          for v, s in zip(limits, slow)},
                per_spectator_seconds_below_0_10_m_s=dict(
                    median=float(np.median(per_person)), p90=float(np.percentile(per_person, 90))))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording_directory", type=Path)
    parser.add_argument("--until", type=float, help="Include recorded frames at or before this simulation second")
    args = parser.parse_args()
    print(json.dumps(audit(args.recording_directory, args.until), indent=2, allow_nan=False))
