"""Register the scenario's transport receiving cells against the packaged model."""
import hashlib
import json
from pathlib import Path

import numpy as np
import shapely
from shapely.geometry import shape

from .floor_seams import HEIGHT_M
from .paths import CACHE, MODEL, ROOT


ADDITIONS = ROOT / "m5_dashboard/public/assembly/direct-pitch/Model-additions-north_end.json"
ATLAS = MODEL / "Arrival-event-north_end-area-atlas.json"
HEIGHTS = MODEL / "Heights.json"
CERTIFICATE = "transport-destinations.json"
SCHEMA = 2
POINT_RADIUS_M = 2.0
EROSION_M = .28
ENDPOINTS = [('Kai Tak D (MTR)', .49), ('Sung Wong Toi D (MTR)', .32),
             ('Special bus area (SWT Road)', .10), ('Arena carpark exit', .02),
             ('Stadium carpark', .02), ('Coach park / Gate Y', .02),
             ('Arena & Mall drop-off', .03)]
ORIGIN_KEY = {'Kai Tak D (MTR)': 'Kai Tak D', 'Sung Wong Toi D (MTR)': 'Sung Wong Toi D',
              'Special bus area (SWT Road)': 'Bus passenger area', 'Arena carpark exit': 'Arena parking pedestrian exit'}


def receiving_cells(atlas, additions, levels, xy, z, owners, surfaces, names, origin_keys):
    """Return disjoint base-node sets. Named atlas bodies take precedence over elevation matching."""
    specs = {r["id"]: r for r in additions["endpoints"]}
    if len(specs) != len(additions["endpoints"]) or set(specs) != set(names):
        raise ValueError("Transport destination names must match the event registration exactly")
    units = float(atlas["model_units_per_metre"])
    if not np.isfinite(units) or units <= 0 or not np.isclose(units, additions["model_units_per_metre"]):
        raise ValueError("Transport registration and atlas use incompatible units")
    origins = {r["id"]: r for r in atlas["origins"]}
    used = np.zeros(len(xy), bool)
    sinks, reports = [], []
    for name in names:
        spec = specs[name]
        point = np.array([spec["x_m"], spec["y_m"]], dtype=float)
        reference_z = float(spec["height_m"])
        if not (np.isfinite(point).all() and np.isfinite(reference_z)):
            raise ValueError(f"{name}: nonfinite destination registration")
        origin = origins[origin_keys[name]] if name in origin_keys else None
        if origin is not None:
            point = np.asarray(origin["source_point_xy"], float) / units
            if np.linalg.norm(point - [spec["x_m"], spec["y_m"]]) > POINT_RADIUS_M:
                raise ValueError(f"{name}: atlas origin and scenario point disagree")
            body = atlas["body_nodes"][origin["body_node"]]
            area_id = body["area_index"]
            area = atlas["areas"][area_id]
            level = origin["level_id"]
            surface = f"flat:{area_id}"
            matches = np.flatnonzero(surfaces == surface)
            if len(matches) != 1 or level not in levels:
                raise ValueError(f"{name}: missing or ambiguous registered surface or level")
            declared = area.get("level_ids", body.get("level_ids", []))
            if declared and level not in declared:
                raise ValueError(f"{name}: origin and floor declare different levels")
            if not declared and not np.isclose(body["elevation_m"], levels[level]["elevation_m"]):
                raise ValueError(f"{name}: origin level disagrees with its registered floor elevation")
            ids = np.flatnonzero(owners == matches[0])
            if "spawn_region" in origin:
                receiving = shape(origin["spawn_region"])
                if receiving.geom_type not in ("Polygon", "MultiPolygon") or not receiving.is_valid:
                    raise ValueError(f"{name}: invalid receiving polygon")
                receiving = receiving.buffer(-EROSION_M * units)
                ids = ids[shapely.intersects_xy(receiving, *(xy[ids].astype(float) * units).T)]
                basis = "atlas receiving polygon on declared floor"
            else:
                ids = ids[np.linalg.norm(xy[ids] - point, axis=1) < POINT_RADIUS_M]
                basis = "atlas point on declared floor"
        else:
            # A plan-view point can coincide with multiple storeys. Require
            # support in the release's receiving radius and modelled elevation.
            near = np.linalg.norm(xy - point, axis=1) < POINT_RADIUS_M
            ids = np.flatnonzero(near & (np.abs(z - reference_z) <= HEIGHT_M))
            ids = ids[np.char.startswith(surfaces[owners[ids]], "flat:")]
            basis = "scenario point and registered model elevation"

        covered = []
        for owner in np.unique(owners[ids]):
            area = atlas["areas"][int(surfaces[owner][5:])]
            polygon = shape(area["geometry"])
            if polygon.geom_type not in ("Polygon", "MultiPolygon") or not polygon.is_valid:
                raise ValueError(f"{name}: invalid source floor polygon")
            group = ids[owners[ids] == owner]
            covered.extend(group[shapely.intersects_xy(polygon, *(xy[group].astype(float) * units).T)])
        ids = np.asarray(covered, dtype=np.int32)
        if not len(ids) or np.unique(owners[ids]).size != 1:
            raise ValueError(f"{name}: no unique supported receiving surface within the registration")
        if np.min(np.linalg.norm(xy[ids] - point, axis=1)) > POINT_RADIUS_M:
            raise ValueError(f"{name}: receiving polygon is too far from the registered point")
        if origin and area["profile"]["kind"] == "constant":
            expected = levels[level]["elevation_m"]
            if np.any(np.abs(z[ids] - expected) > HEIGHT_M) or abs(reference_z - expected) > HEIGHT_M:
                raise ValueError(f"{name}: receiving cells disagree with the declared floor elevation")
        if used[ids].any():
            raise ValueError(f"{name}: overlaps a different destination's receiving cells")
        used[ids] = True
        sinks.append(ids)
        reports.append(dict(name=name, evidence=spec["evidence"], source_confidence=spec["confidence"],
                            registration=basis, declared_level=origin is not None,
                            atlas_source_id_present=bool(origin and origin.get("source_id")),
                            receiving_cells=len(ids), max_model_height_difference_m=float(np.max(np.abs(z[ids]-reference_z)))))
    return sinks, reports


def registered_sinks(atlas, xy, z, owners, surfaces):
    additions = json.loads(ADDITIONS.read_bytes())
    levels = json.loads(HEIGHTS.read_bytes())["levels"]
    return receiving_cells(atlas, additions, levels, xy, z, owners, surfaces,
                           [name for name, _ in ENDPOINTS], ORIGIN_KEY)


def registration_hashes(cache):
    directory = Path(__file__).parent
    builders = ("destinations.py", "floor_grid.py", "floor_seams.py", "vertical_links.py",
                "ground_geometry.py", "final_build.py", "connect.py")
    inputs = (ADDITIONS, *sorted(MODEL.glob("*.json")), *sorted((MODEL.parent / "source").glob("*.json")),
              *sorted((MODEL.parent / "routes").glob("*.json")), *(directory / name for name in builders))
    files = ("graph.npz", "registered-edges.npz", "choice-edges.npz", "walk.npz",
             "remaining-time.npy", "successors.npy")
    hashes = {}
    for path in (*inputs, *(cache / name for name in files)):
        with path.open("rb") as stream:
            hashes[path.name] = hashlib.file_digest(stream, "sha256").hexdigest()
    return hashes


def save_registration(reports, cache=CACHE):
    contents = dict(schema=SCHEMA, destinations=reports, sha256=registration_hashes(cache))
    path = cache / CERTIFICATE
    temp = path.with_suffix(".new")
    temp.write_text(json.dumps(contents, indent=2), encoding="utf-8")
    temp.replace(path)


def verify_registration(cache=CACHE):
    path = cache / CERTIFICATE
    try:
        data = json.loads(path.read_bytes())
        valid = data["schema"] == SCHEMA and data["sha256"] == registration_hashes(cache)
    except (OSError, KeyError, ValueError):
        valid = False
    if not valid:
        raise ValueError("Transport destination registration is missing or stale. "
                         "Rebuild with python -m sim_review.final_build all")
    return data


if __name__ == "__main__":
    print(json.dumps(verify_registration()["destinations"], indent=2))
