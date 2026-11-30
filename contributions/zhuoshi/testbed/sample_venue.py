"""Create a deterministic subset of M1 seats for development runs on the same geometry."""
import argparse
import json
import shutil
from pathlib import Path

import numpy as np

from contracts.venue import M1_OUT


def sample_venue(source, output, people, seed=1):
    manifest = json.loads((source / "venue_manifest.json").read_text(encoding="utf-8"))
    files = manifest["files"]
    spawn = json.loads((source / files["spawn"]).read_text(encoding="utf-8"))
    seats = [(z, i) for z, points in spawn["zones"].items() for i in range(len(points))]
    if not 1 <= people <= len(seats):
        raise ValueError("Sample size must be between 1 and the number of M1 seats")
    chosen = {z: [] for z in spawn["zones"]}
    for idx in sorted(np.random.default_rng(seed).choice(len(seats), people, replace=False)):
        z, i = seats[idx]
        chosen[z].append(i)
    for z, indices in chosen.items():
        for key in ("zones", "z"):
            spawn[key][z] = [spawn[key][z][i] for i in indices]
        manifest["zones"][z]["capacity"] = len(indices)
    manifest["scope"]["sample"] = {"people": people, "seed": seed, "parent_capacity": len(seats)}
    manifest["scope"]["capacity"] = people
    graph = json.loads((source / files["graph"]).read_text(encoding="utf-8"))
    for node in graph["nodes"]:
        node["capacity"] = manifest["zones"][node["id"]]["capacity"]
    output.mkdir(parents=True, exist_ok=False)
    # A standalone testbed input. Visualization assets still belong to the original venue.
    for key in ("walkable", "lines", "displays"):
        shutil.copyfile(source / files[key], output / files[key])
    zones = json.loads((source / files["zones"]).read_text(encoding="utf-8"))
    for f in zones["features"]:
        f["properties"]["capacity"] = manifest["zones"][f["id"]]["capacity"]
    for name, data in (("venue_manifest.json", manifest), (files["graph"], graph),
                       (files["zones"], zones), (files["spawn"], spawn)):
        (output / name).write_text(json.dumps(data), encoding="utf-8")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=M1_OUT)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--people", type=int, required=True)
    parser.add_argument("--seed", type=int, default=1)
    args = parser.parse_args()
    sample_venue(args.source, args.out, args.people, args.seed)

