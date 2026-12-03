"""Aggregate source-ID, floor, network and replay checks for stadium passages."""
import argparse
from collections import Counter
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3

import numpy as np
import shapely
from shapely.geometry import LineString, shape

from .floor_seams import HEIGHT_M
from .stadium_boundary import load_stadium_boundary
from .stadium_exit_audit import read_frames


UPSTREAM = "https://github.com/tranhmor/kaitak-stadium-twin"
REVISION = "9196766a645bdc427cc425e29574660480d1c826"
# Frozen JSON contents. Ignore only checkout line-ending conversion.
HASHES = {
    "north": ("7ff7ba03f3c299a3910b18d84b8e0fabfa08b4f534ff725ce66afd109c254f22",
              "74ac63803590501af0b0179bceabcdb9ed40f6b1203775781b96732bc43d83b5",
              "fcc2ab16371f54bebc96ba8289c8fb4117b5767482ee7c5ac2d8e6f0d1c5cdeb"),
    "south": ("81d0a3f771f4dc366326a3c471ca37a92b2d94ffb3ebffc5061d2222caa5be70",
              "b6d2d6d4e4dc8d990c1276fe905b5f5b508ad1653ab09cc6104b8aed2d86df98",
              "53d816401d076a45477aabd02dd2c5aba54014868d5860105c38cc3ccc4dcd6f"),
}


def load(path):
    return json.loads(path.read_bytes())


def read_preset(upstream, stage):
    files = ("venue_manifest.json", "graph.json", "zones.geojson")
    rows = []
    for name, expected in zip(files, HASHES[stage]):
        raw = (upstream / f"m1_venue/out/presets/full_{stage}_end" / name).read_bytes()
        if hashlib.sha256(raw.replace(b"\r\n", b"\n")).hexdigest() != expected:
            raise ValueError(f"Preset differs from the pinned {stage} {name}")
        rows.append(json.loads(raw))
    return rows


def team_xy(x, y, matrix, units, bowl_centre):
    # Upstream m1_venue/full/frame.py uses a bowl-centred glTF scene.
    return (matrix[0, 0]*units*x + matrix[0, 1]*units*y + matrix[0, 3] + bowl_centre[0],
            -matrix[2, 0]*units*x - matrix[2, 1]*units*y - matrix[2, 3] + bowl_centre[1])


def crosswalk(preset, graph, polygons, native, heights, seams, bowl, registration):
    if any(preset["frame"][k] != registration["team_frame"][k] for k in ("origin_E", "origin_N", "axes", "units", "bowl_centre")):
        raise ValueError("Team frame mismatch")
    matrix = np.array(registration["model_to_scene"])
    if matrix.shape != (4, 4) or not np.allclose(matrix[[0, 2], 2], 0):
        raise ValueError("Expected planar model-to-team registration")
    gates = preset["gates"]
    geom = {f["id"]: shape(f["geometry"]) for f in polygons["features"] if f["id"] in gates}
    connected = {row["id"] for row in seams if row["cell_pairs"] > 0}
    all_doors, matched, wired_zones, spatial = set(), set(), set(), set()
    for key in gates:
        zone = preset["zones"][key]
        for ident in zone["doors"]:
            all_doors.add(ident)
            f = native.get(ident)
            if not f or f["source_layer"] != "mapxus_gate" or f["level"] != zone["level"]:
                continue
            if abs(heights[f["level_id"]]["elevation_m"] - zone["elevation_m"]) > 1e-5:
                continue
            matched.add(ident)
            if ident in connected:
                wired_zones.add(key)
            for line in f["lines"]:
                x, y = np.array(line).T
                stroke = LineString(np.column_stack(team_xy(x, y, matrix, 1, preset["frame"]["bowl_centre"])))
                if geom[key].intersects(stroke):
                    spatial.add(ident)
                    break
    by_kind = Counter(z["type"] for z in preset["zones"].values())
    sources = {z["source_id"] for z in preset["zones"].values() if z["type"] == "portal"}
    terminal = set().union(*(routes.keys() for routes in graph["routes"].values())) & set(gates)
    count = dict(zones=by_kind.total(), portal_zones=by_kind["portal"], tunnel_zones=by_kind["tunnel"],
                 portal_matches_upper=len(sources & {p["aisle_id"] for p in bowl["portals"]}),
                 portal_matches_lower=len(sources & {p["id"] for p in bowl["lower_portals"]}),
                 portal_matches_pitch=len(sources & {p["id"] for p in bowl["pitch_portals"]}),
                 exterior_gate_nodes=len(gates), distinct_gate_labels=len({g["ref"] for g in gates.values()}),
                 origin_route_table_gate_nodes=len(terminal),
                 referenced_source_doors=len(all_doors), same_id_level_and_elevation=len(matched),
                 door_strokes_intersecting_registered_zone=len(spatial),
                 door_ids_with_supported_cell_pairs=len(matched & connected),
                 gate_nodes_with_supported_cell_pairs=len(wired_zones),
                 distinct_labels_with_supported_cell_pairs=len({gates[k]["ref"] for k in wired_zones}))
    return count, [geom[k] for k in gates], np.array([preset["zones"][k]["elevation_m"] for k in gates])


def sampled_gate_zones(frames, polygons, levels, matrix, units, bowl_centre, boundary):
    """Positive sampled occupancy and exits bracketed by two active in-zone samples."""
    observed = np.zeros(len(polygons), bool)
    bracketed = np.zeros_like(observed)
    previous_gate = previous_inside = previous_t = None
    for t, xyz, state in frames:
        if previous_t is not None and not 0 < t - previous_t <= 10.000001:
            raise ValueError("Missing or unordered replay interval")
        active = np.flatnonzero(state == 1)
        gate = np.full(len(state), -1, np.int32)
        inside = np.zeros(len(state), bool)
        x, y = team_xy(xyz[active, 0], xyz[active, 1], matrix, units, bowl_centre)
        for i, (poly, h) in enumerate(zip(polygons, levels)):
            west, south, east, north = poly.bounds
            idx = np.flatnonzero((x > west) & (x < east) & (y > south) & (y < north)
                                 & (np.abs(xyz[active, 2] - h) <= HEIGHT_M))
            identities = active[idx[shapely.contains_xy(poly, x[idx], y[idx])]]
            # A single observation in overlapping gate zones is ambiguous.
            gate[identities] = np.where(gate[identities] == -1, i, -2)
        current = np.flatnonzero(gate >= 0)
        if len(current):
            observed[gate[current]] = True
            inside[current] = boundary.inside(xyz[current, 0], xyz[current, 1])
            if previous_gate is not None:
                crossings = current[(gate[current] == previous_gate[current]) & previous_inside[current] & ~inside[current]]
                bracketed[gate[crossings]] = True
        previous_gate, previous_inside, previous_t = gate, inside, t
    return dict(zones_with_active_sample_inside=int(observed.sum()),
                zones_bracketing_observed_building_exit=int(bracketed.sum()),
                exact_distinct_exterior_apertures_traversed=None)


def stand_and_transport(run, summary):
    with np.load(run / "gate-assignments.npz") as assignment, np.load(run / summary["state_file"]) as state:
        if not np.array_equal(assignment["seat"], state["seat"]):
            raise ValueError("Mismatched stand assignment and end-state identities")
        stand = assignment["gate"] >= 0
        handoff = stand & np.isfinite(state["concourse"])
        done = np.isfinite(state["arrived"])
        return dict(stand_population=int(stand.sum()), stand_handoffs=int(handoff.sum()),
                    assigned_stand_aisles=len(np.unique(assignment["gate"][stand])),
                    observed_stand_aisles=len(np.unique(assignment["gate"][handoff])),
                    assigned_stand_anchors=len(np.unique(assignment["anchor"][stand])),
                    observed_stand_anchors=len(np.unique(assignment["anchor"][handoff])),
                    pitch_population=int((~stand).sum()), pitch_handoffs=int(np.isfinite(state["concourse"][~stand]).sum()),
                    distinct_pitch_apertures_traversed=None,
                    assigned_transport_destinations=len(np.unique(state["endpoint"])),
                    observed_transport_destinations=len(np.unique(state["endpoint"][done])))


def audit(course, upstream, cache, run, replay):
    summary_files = list(run.glob("north-*s.json"))
    if len(summary_files) != 1:
        raise ValueError("Expected one run summary")
    summary = load(summary_files[0])
    certificate = hashlib.sha256((cache/"transport-destinations.json").read_bytes()).hexdigest()
    if summary["graph_registration_sha256"] != certificate or summary["relocations"] or summary["relocation_enabled"]:
        raise ValueError("Audit requires the matching unassisted run")
    native = load(course/"data/source/Native-model.json")
    features = {f["id"]: f for f in native["features"]}
    heights = load(course/"data/model/Heights.json")["levels"]
    bowl = load(course/"data/model/Bowl-access.json")
    seams = load(cache/"walking-seams.json")["doors"]
    registration = load(course/"m5_dashboard/public/assembly/direct-pitch/Manifest.json")
    with replay.open("rb") as stream:
        replay_sha = hashlib.file_digest(stream, "sha256").hexdigest()
    output = dict(upstream=UPSTREAM, revision=REVISION, graph_registration_sha256=certificate,
                  replay_sha256=replay_sha, local_run_observed_s=summary["sim_s"], height_tolerance_m=HEIGHT_M,
                  upstream_frame="m1_venue/full/frame.py", upstream_preset_hashes=HASHES,
                  presets={}, local_run=stand_and_transport(run, summary))
    for stage in ("north", "south"):
        count, zones, elevations = crosswalk(*read_preset(upstream, stage), features, heights, seams, bowl, registration)
        output["presets"][stage] = count
        if stage == "north":
            with closing(sqlite3.connect(replay.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                meta = json.loads(db.execute("SELECT info FROM meta").fetchone()[0])
                if (meta["graph_registration_sha256"] != certificate or meta.get("layout") != "north_end"
                        or meta.get("relocation_enabled") is not False or meta["people"] != summary["people"]
                        or db.execute("SELECT max(t) FROM frames").fetchone()[0] != summary["sim_s"]):
                    raise ValueError("Replay provenance differs from the run")
                output["local_run"].update(sampled_gate_zones(
                    read_frames(db, meta["people"]), zones, elevations, np.array(registration["model_to_scene"]),
                    meta["model_units_per_metre"], registration["team_frame"]["bowl_centre"],
                    load_stadium_boundary(course/"data/source/Native-model.json")))
    output["interpretation"] = ("Native door IDs, levels, heights, and original gate zones support the crosswalk. "
        "A supported walking edge describes modeled connectivity. In-zone samples show location only. "
        "Two successive active samples in one uniquely identified gate zone can bracket a change from inside "
        "to outside the stadium footprint. The ten-second replay cannot identify an exact door traversal. "
        "Stand handoff IDs, pitch passages, exterior gate zones and transport endpoints are distinct.")
    return output


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("course", "upstream", "cache", "run", "replay"):
        parser.add_argument(name, type=Path)
    print(json.dumps(audit(**vars(parser.parse_args())), ensure_ascii=False, indent=2))
