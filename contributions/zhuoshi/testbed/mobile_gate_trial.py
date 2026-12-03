"""Compare optional phone notices for nearby exterior gates on the west-half JuPedSim model."""
import argparse
import hashlib
import json
from pathlib import Path

import numpy as np

from contracts.venue import Venue
from testbed.microscopic import JuPedSimTestbed


def preferred_gate(distances, current, approach_counts, service_rate):
    """Compare the walking time and observed approach load of the two nearest open gates."""
    nearby = sorted(distances, key=distances.get)[:2]
    if current not in nearby or len(nearby) < 2:
        return None
    other = next(g for g in nearby if g != current)
    # These scenario assumptions affect only a phone suggestion, never the walking kernel.
    gain_s = (distances[current] - distances[other]) / 1.34
    gain_s += (approach_counts[current] - approach_counts[other]) / service_rate
    return other if approach_counts[current] > approach_counts[other] and gain_s >= 10 else None


def sample_tracks(tb):
    """West model XY in local metres, plus display height from the current M1 zone."""
    xy = np.array([seat for _, seat in tb.seats], dtype=np.float32)
    state = np.where(tb.zones < 0, 3, 0).astype(np.uint8)
    if tb.previous:
        people = [tb.active[agent] for agent in tb.previous]
        xy[people] = list(tb.previous.values())
        state[people] = 1
    heights = np.array([tb.v.zones[z]["centroid"][2] for z in tb.v.zone_ids], dtype=np.float32)
    return np.column_stack((xy, heights[np.maximum(tb.zones, 0)])), state


def run(app, seconds, seed, tracks_path=None):
    venue = Venue()
    tb = JuPedSimTestbed(seed=seed, p_follow=0.5, venue=venue)
    assumed = venue.manifest["assumed"]
    service_rate = np.prod([assumed[k]["value"] for k in
                            ("gate_width_m", "specific_flow_pps_per_m", "gate_flow_share")])
    catchments = {g: [venue.index[z] for z in {g, *venue.zones[g]["neighbors"]}] for g in venue.gates}
    initial = hashlib.sha256()
    initial.update(json.dumps(tb.seats).encode())
    initial.update(json.dumps(sorted(tb.pending)).encode())
    initial.update(json.dumps(tb.targets).encode())
    initial.update(tb.follow.tobytes())
    initial.update(tb.speed.tobytes())
    received, accepted, actual = set(), {}, set()
    samples = []
    positions, states, frames = [], [], []
    if tracks_path:
        xyz, state = sample_tracks(tb)
        positions.append(xyz)
        states.append(state)
        frames.append(0)
    for t in range(1, seconds + 1):
        tb.step(1)
        for event in tb.drain_events():
            if event["type"] == "exit" and accepted.get(event["person"]) == event["gate"]:
                actual.add(event["person"])
        if app and t % 15 == 0 and t < seconds:
            active_people = list(tb.active.values())
            counts = np.bincount(tb.zones[active_people], minlength=len(venue.zone_ids))
            loads = {g: sum(counts[indices]) for g, indices in catchments.items()}
            cache = {}
            for agent, i in tb.active.items():
                zone = venue.zone_ids[tb.zones[i]]
                if i in received or zone in venue.gates or not venue.is_walking(zone):
                    continue
                current = tb.targets[i]
                key = zone, current
                if key not in cache:
                    cache[key] = preferred_gate(tb.dist[zone], current, loads, service_rate)
                alternative = cache[key]
                if alternative is None:
                    continue
                received.add(i)
                if tb.follow[i]:
                    tb._retarget(agent, i, zone, alternative)
                    accepted[i] = alternative
        if t % 60 == 0 or t == seconds or tb.exited() == tb.n:
            samples.append(dict(t_s=t, exited=tb.exited(), received=len(received),
                                accepted=len(accepted), exited_at_suggested_gate=len(actual)))
        if tracks_path and (t % 10 == 0 or t == seconds or tb.exited() == tb.n):
            xyz, state = sample_tracks(tb)
            positions.append(xyz)
            states.append(state)
            frames.append(t)
        if tb.exited() == tb.n:
            break
    if tracks_path:
        np.savez_compressed(tracks_path, t_s=frames, positions=positions, states=states,
                            initial_sha256=initial.hexdigest(), app=app)
    return dict(scope="west-half exterior gate stages", seed=seed, people=tb.n, named_exit_stages=len(venue.gates),
                initially_matched_sha256=initial.hexdigest(), app=app,
                assumptions=dict(refresh_s=15, individual_acceptance_probability=.5, candidate_nearest_gates=2,
                                 minimum_expected_gain_s=10, forced_gate_closures=0),
                samples=samples, last=samples[-1])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--app", choices=("on", "off"), required=True)
    parser.add_argument("--seconds", type=int, default=900)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--tracks", type=Path, help="Optional .npz for rendering the ten-second samples.")
    args = parser.parse_args()
    if args.seconds < 1:
        parser.error("Choose a positive duration.")
    result = run(args.app == "on", args.seconds, args.seed, args.tracks)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(result["last"], flush=True)
