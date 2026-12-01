import numpy as np
from shapely.geometry import Polygon, mapping

from sim_review.audit_floor_grid import audit_floor_grid


def test_grid_audit_checks_source_polygon_with_hole_in_model_units():
    polygon = Polygon([(0, 0), (8, 0), (8, 8), (0, 8)],
                      holes=[[(2, 2), (6, 2), (6, 6), (2, 6)]])
    crossed = Polygon([(0, 0), (2, 2), (0, 2), (2, 0)])
    atlas = {"model_units_per_metre": 2,
             "areas": [{"geometry": mapping(poly)} for poly in (polygon, crossed)]}
    # First five centers on flat:0 are in the interior, on the outer boundary,
    # on the hole boundary, inside the hole, and beyond the outer boundary.
    graph = dict(surf_id=np.array(["flat:0", "aisle", "flat:1"]),
                 off=np.array([0, 5, 6, 7]), cell_area=np.array([0, 0, 0, 1, 0, 1, 2]),
                 cell_x=np.array([.5, 0, 1, 2, 6, 100, .5]),
                 cell_y=np.array([.5, 2, 2, 2, 2, 100, .5]))
    assert audit_floor_grid(graph, atlas) == dict(
        flat_surfaces=2, flat_centers=6, owner_mismatches=1,
        invalid_polygons=1, unchecked_centers=1, outside_centers=2,
        max_outside_m=2.0, model_units_per_metre=2.0)
