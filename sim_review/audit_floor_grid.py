"""Compare compiled flat-grid centers with their original XY floor polygons."""
import json

import numpy as np
import shapely
from shapely.geometry import shape

from .paths import CACHE, MODEL


def audit_floor_grid(graph, atlas):
    """Count outer and hole boundaries as covered. Report distances in metres."""
    units = float(atlas["model_units_per_metre"])
    if not np.isfinite(units) or units <= 0:
        raise ValueError("model_units_per_metre must be finite and positive")

    # These arrays are compressed in graph.npz. Read each only once.
    x, y = graph["cell_x"], graph["cell_y"]
    owners, offsets = graph["cell_area"], graph["off"]
    result = dict(flat_surfaces=0, flat_centers=0, owner_mismatches=0,
                  invalid_polygons=0, unchecked_centers=0, outside_centers=0,
                  max_outside_m=0.0, model_units_per_metre=units)
    for surface, name in enumerate(graph["surf_id"]):
        if not name.startswith("flat:"):
            continue
        cells = slice(offsets[surface], offsets[surface + 1])
        size = cells.stop - cells.start
        result["flat_surfaces"] += 1
        result["flat_centers"] += int(size)
        result["owner_mismatches"] += int(np.count_nonzero(owners[cells] != surface))
        area = atlas["areas"][int(name.removeprefix("flat:"))]
        polygon = shape(area["geometry"])
        if polygon.is_empty or not polygon.is_valid:
            result["invalid_polygons"] += 1
            result["unchecked_centers"] += int(size)
            continue

        # Grid XY is in metres. Use the native polygon including every hole.
        model_x = x[cells].astype(np.float64) * units
        model_y = y[cells].astype(np.float64) * units
        shapely.prepare(polygon)
        outside = ~shapely.intersects_xy(polygon, model_x, model_y)
        if np.any(outside):
            result["outside_centers"] += int(np.count_nonzero(outside))
            points = shapely.points(model_x[outside], model_y[outside])
            farthest_m = float(np.max(shapely.distance(points, polygon))) / units
            result["max_outside_m"] = max(result["max_outside_m"], farthest_m)
    return result


def main():
    atlas_path = MODEL / "Arrival-event-north_end-area-atlas.json"
    graph_path = CACHE / "graph.npz"
    if not atlas_path.is_file():
        raise SystemExit("Extract course-data.zip into the handoff package first.")
    if not graph_path.is_file():
        raise SystemExit("Build the walking graph with python -m sim_review.final_build all first.")
    atlas = json.loads(atlas_path.read_bytes())
    with np.load(graph_path) as graph:
        print(json.dumps(audit_floor_grid(graph, atlas), indent=2))


if __name__ == "__main__":
    main()
