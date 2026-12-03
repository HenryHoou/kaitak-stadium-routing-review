"""Regression tests for graph erosion scaling, escalator lanes, and dynamic routing."""
import numpy as np
import pytest

pytest.importorskip("scipy")
pytest.importorskip("numba")

from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from shapely.geometry import box, mapping

from sim_review.dynamic_routing import DynamicRouter
from sim_review.run_final import advance, detour_state, occupancy_grid, space
from sim_review.vertical_links import escalators


def test_dynamic_router_diverts_around_congested_corridor_and_preserves_physical_speed():
    # Two parallel routes from node 0 to sink node 4:
    #   Short route: 0 -> 1 -> 2 -> 4 (length 1.8 m, free-flow 1.44 s)
    #   Wide detour: 0 -> 5 -> 6 -> 7 -> 4 (length 3.0 m, free-flow 2.40 s)
    xy = np.array([
        [0.0, 0.0],
        [0.6, 0.0],
        [1.2, 0.0],
        [1.8, 0.0],   # sink
        [0.0, 1.2],
        [0.6, 1.2],
        [1.2, 1.2],
        [1.8, 1.2],
    ], dtype=np.float32)
    z = np.zeros(len(xy), dtype=np.float32)
    areas = np.zeros(len(xy), dtype=np.int32)
    edges = [
        (0, 1), (1, 2), (2, 3),
        (0, 4), (4, 5), (5, 6), (6, 7), (7, 3),
    ]
    src = np.array([a for a, _ in edges], dtype=np.int32)
    dst = np.array([b for _, b in edges], dtype=np.int32)
    cost = np.linalg.norm(xy[dst] - xy[src], axis=1).astype(np.float32) / 1.25
    portal = np.zeros(len(edges), dtype=bool)
    graph = csr_matrix((cost, (src, dst)), shape=(len(xy), len(xy)))
    ptr, idx, data = graph.indptr, graph.indices, graph.data

    static_dist, static_pred, _ = dijkstra(
        graph.T, directed=True, indices=[3], min_only=True, return_predecessors=True
    )
    field = static_dist[None, :].astype(np.float32).copy()
    parent = static_pred[None, :].astype(np.int32).copy()
    assert parent[0, 0] == 1  # Free-flow chooses the shorter corridor

    router = DynamicRouter(
        len(xy), xy, z, areas, ptr, idx, data, portal, field,
        interval_s=15.0, ema_alpha=1.0, flat_k=3.5, bottleneck_k=6.0, entry_penalty_s=4.0,
    )
    # Pack 12 walkers onto the short corridor nodes (1, 2) -> high local density.
    packed_x = np.array([0.6] * 6 + [1.2] * 6, dtype=np.float64)
    packed_y = np.zeros(12, dtype=np.float64)
    packed_z = np.zeros(12, dtype=np.float64)
    updated = router.update(packed_x, packed_y, packed_z, np.array([0], dtype=np.int32), field, parent)

    assert updated == 1
    assert field[0, 3] == 0.0
    assert parent[0, 0] == 4  # Diverted to the uncongested parallel corridor!

    # Now verify that walking along a congested edge with dynamic_routing=True
    # uses the registered physical edge cost (0.48 s), NOT the inflated dynamic field difference.
    x = np.array([0.0], dtype=np.float64)
    y = np.array([0.0], dtype=np.float64)
    height = np.array([0.0], dtype=np.float64)
    cell = np.array([0], dtype=np.int32)
    frac = np.array([0.0], dtype=np.float64)
    aim = np.array([1], dtype=np.int32)  # Force step along congested 0 -> 1 edge (0.6 m)
    done = np.array([np.nan], dtype=np.float64)
    grid, origin = occupancy_grid(xy, z)
    grid[space(0.0, 0.0, 0.0, origin)] = 1
    travel = np.zeros(1, dtype=np.float64)
    advance(
        ids=np.array([0], dtype=np.int64), cell=cell, frac=frac, aim=aim,
        ep=np.array([0], dtype=np.int32), speed=np.array([1.25], dtype=np.float32),
        xy=xy, z=z, field=field, parent=parent, ptr=ptr, idx=idx, cost=data, portal=portal,
        occ=np.zeros(len(xy), dtype=np.int32), dt=0.5, x=x, y=y, height=height,
        done=done, release=np.zeros(1), clock=0.0, bridge_area=np.array([-1, -2]),
        areas=areas, visits=np.zeros((1, 2), dtype=np.int32), base_n=len(xy),
        local_exit=np.array([np.nan]), adaptive=False, branch_field=field,
        branch_parent=parent, approaches=np.zeros(field.shape, dtype=bool),
        mode=np.array([-1], dtype=np.int32), station_pick=np.array([-1], dtype=np.int32),
        choice_time=np.array([np.nan]), quiet_pick=np.array([-1], dtype=np.int32),
        preference=np.zeros(1), bucket=np.arange(len(xy), dtype=np.int32),
        count=np.zeros(len(xy), dtype=np.int32), start_cell=cell.copy(),
        seat_row=np.array([-1], dtype=np.int32), seat_ptr=np.zeros(1, dtype=np.int32),
        target=np.array([-1], dtype=np.int32), aisle=np.array([-1], dtype=np.int32),
        seat_stats=np.full((1, 2), -1, dtype=np.int32), ox=np.zeros(1), oy=np.zeros(1),
        grid=grid, origin=origin, previous=np.array([-1], dtype=np.int32),
        waiting=np.zeros(1, dtype=bool), events=np.zeros(7, dtype=np.int64),
        travel=travel, wait_since=np.array([np.inf]), steer=False, pitch_start=len(xy),
        detours=detour_state(1), dynamic_routing=True,
    )
    # In 0.5 s at 1.25 m/s, the walker completes the 0.6 m (0.48 s) physical edge to node 1.
    assert cell[0] == 1
    assert travel[0] >= 0.6 - 1e-6


def test_escalator_registers_rounded_parallel_lanes_across_full_width():
    # A 1.76 m wide escalator (1.76 / 0.6 = 2.93) should register 3 distinct downhill lanes.
    low = box(-0.5, -1.0, 0.5, 1.0)
    high = box(9.5, -1.0, 10.5, 1.0)
    corridor = box(-0.5, -1.0, 10.5, 1.0)
    atlas = dict(model_units_per_metre=1.0, transfers=[], areas=[
        {"geometry": mapping(low)},
        {"geometry": mapping(high)},
    ])
    flight = dict(
        kind="escalator", id="wide-esc", surface_ids=["esc"],
        full_source_area_m2=17.6,  # 10 m length * 1.76 m width
        terminals=[dict(xy=[0.0, 0.0]), dict(xy=[10.0, 0.0])],
        terminal_areas=[
            dict(geometry=mapping(low), reference_elevation_m=0.0),
            dict(geometry=mapping(high), reference_elevation_m=5.0),
        ],
    )
    vertical = dict(flights=[flight], surfaces=[dict(id="esc", geometry=mapping(corridor))])
    ys = [-0.6, 0.0, 0.6]
    xy = np.array([[0.0, y] for y in ys] + [[10.0, y] for y in ys], dtype=np.float32)
    z = np.array([0.0] * 3 + [5.0] * 3, dtype=np.float32)
    owners = np.array([0, 0, 0, 1, 1, 1], dtype=np.int32)
    names = np.array(["flat:0", "flat:1"])

    pairs, costs, report = escalators(atlas, vertical, names, owners, xy, z, 0.6, 0.65)
    assert report == {"registered_downhill": 1}
    assert len(pairs) == 3
    assert len(set(pairs[:, 0])) == 3 and len(set(pairs[:, 1])) == 3
    np.testing.assert_allclose(costs, np.hypot(10.0, 5.0) / 0.65, rtol=1e-2)
