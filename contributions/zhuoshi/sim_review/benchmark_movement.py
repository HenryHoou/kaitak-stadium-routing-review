"""Run small unassisted movement benchmarks without downloading the venue model.

Fixed agents in the release-delay cases occupy physical space until released.
All routes, distances, populations, and release times here are synthetic.
"""
import json

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from .run_final import CELL_LIMIT, MOVEMENT_COUNT_NAMES, advance, movement_counts, occupancy_grid, space


def run_case(points, edges, sinks, starts, *, destinations=None, hold_until=None,
             surfaces=None, speed=1.25, horizon=12., time_step=.5):
    xy = np.asarray(points, "f4")
    z = np.zeros(len(points), "f4")
    cell = np.array(starts, "i4")
    people = len(cell)
    sources, targets = np.asarray(edges, dtype="i4").reshape(-1, 2).T
    weights = np.linalg.norm(xy[targets] - xy[sources], axis=1) / 1.25
    graph = csr_matrix((weights, (sources, targets)), shape=(len(points), len(points)))
    costs, parents = [], []
    for goal in sinks:
        cost, parent, _ = dijkstra(graph.T, indices=goal, min_only=True, return_predecessors=True)
        costs.append(cost)
        parents.append(parent)
    costs = np.array(costs, "f4")
    parents = np.array(parents, "i4")

    def integers(value):
        return np.full(people, value, "i4")

    def floats(value):
        return np.full(people, value, "f8")

    x, y = xy[cell].astype("f8").T.copy()
    height = floats(0.)
    done = floats(np.nan)
    grid, origin = occupancy_grid(xy, z)
    for px, py in zip(x, y):
        grid[space(px, py, 0., origin)] += 1
    events = np.zeros(7, "i8")
    reasons = np.zeros(len(MOVEMENT_COUNT_NAMES), "i8")
    occ = np.zeros(len(points), "i4")
    ready = floats(0.) if hold_until is None else np.asarray(hold_until)
    # The production kernel accepts both base and optional adaptive route state.
    # These cases exercise the base graph, with ordinary steering and no relocation.
    state = dict(
        cell=cell, frac=floats(0.), aim=integers(-1),
        ep=integers(0) if destinations is None else np.array(destinations, "i4"),
        speed=np.full(people, speed, "f4"), xy=xy, z=z, field=costs, parent=parents,
        ptr=graph.indptr, idx=graph.indices, cost=graph.data, portal=np.zeros(graph.nnz, bool),
        occ=occ, dt=time_step, x=x, y=y, height=height, done=done, release=ready,
        bridge_area=np.array([-1, -2]), areas=np.zeros(len(points), "i4") if surfaces is None else np.asarray(surfaces),
        visits=np.zeros((people, 2), "i4"), base_n=len(points), local_exit=floats(np.nan),
        adaptive=False, branch_field=costs, branch_parent=parents, approaches=np.zeros(costs.shape, bool),
        mode=integers(-1), station_pick=integers(-1), choice_time=floats(np.nan), quiet_pick=integers(-1),
        preference=floats(0.), bucket=np.arange(len(points)), count=occ, start_cell=cell.copy(),
        seat_row=integers(-1), seat_ptr=np.zeros(1, "i4"), target=integers(-1), aisle=integers(-1),
        seat_stats=np.full((people, 2), -1, "i4"), ox=floats(0.), oy=floats(0.),
        grid=grid, origin=origin, previous=integers(-1), waiting=np.zeros(people, bool),
        events=events, steer=True, pitch_start=len(points), reason_counts=reasons,
    )
    peak = int(grid.max())
    peak_waiting = 0
    waiting_person_seconds = 0.
    for step in range(round(horizon / time_step)):
        clock = step * time_step
        present = np.isnan(done)
        occ[:] = np.bincount(cell[present], minlength=len(points))
        advance(ids=np.flatnonzero(present & (ready <= clock)), clock=clock, **state)
        # Snapshot of walkers still waiting after a rejected transfer at the
        # end of the step. Fixed downstream occupants are excluded.
        waiting = np.count_nonzero(state["waiting"] & np.isnan(done) & (ready <= clock))
        peak_waiting = max(peak_waiting, waiting)
        waiting_person_seconds += time_step * waiting
        # Independently reconstruct occupancy, including the downstream walkers
        # held in place. This checks both capacity and identity conservation.
        census = np.zeros_like(grid, dtype="i4")
        for person in np.flatnonzero(np.isnan(done)):
            census[space(x[person], y[person], height[person], origin)] += 1
        if not np.array_equal(census, grid) or census.max() > CELL_LIMIT:
            raise AssertionError(f"Physical occupancy mismatch after step {step}")
        peak = max(peak, int(census.max()))
        if np.isfinite(done).all():
            break
    arrivals = done[np.isfinite(done)]
    counts = movement_counts(reasons)
    if counts["edge_end_capacity"] + counts["edge_interior_capacity"] != events[0]:
        raise AssertionError("Movement rejection counters do not balance")
    return dict(people=people, arrived=len(arrivals), max_cell_occupancy=peak,
                step_s=time_step, peak_waiting=peak_waiting, sampled_waiting_person_s=waiting_person_seconds,
                first_arrival_s=float(arrivals.min()) if len(arrivals) else None,
                clearance_s=float(arrivals.max()) if len(arrivals)==people else None,
                blocked_attempts=int(events[0]), resumed_after_wait=int(events[1]),
                retargets=int(events[5]), movement_counts=counts)


def benchmarks():
    corridor = dict(points=[(0, 0), (.6, 0), (1.2, 0)], edges=[(0, 1), (1, 2)], sinks=[[2]])
    return {
        "free_corridor": run_case(**corridor, starts=[0], speed=.25),
        "free_corridor_quarter_second": run_case(**corridor, starts=[0], speed=.25, time_step=.25),
        "same_direction_stream": run_case([(i*.6, 0) for i in range(8)],
                                          [(i,i+1) for i in range(7)], [[7]], np.repeat(np.arange(6), 2)),
        "downstream_release": run_case(**corridor, starts=[0, 1, 1], hold_until=[0, 2, 2]),
        "merge": run_case([(-.6, 0), (0, -.6), (0, 0), (.6, 0)],
                          [(0, 2), (1, 2), (2, 3)], [[3]], [0, 0, 1, 1]),
        "opposing_exchange": run_case([(0, 0), (.6, 0)], [(0, 1), (1, 0)],
                                      [[1], [0]], [0, 0, 1, 1], destinations=[0, 0, 1, 1]),
        "reversible_fork": run_case([(0, 0), (1.8, 0), (0, 1.8), (0, 2.4), (.6, 0)],
                                    [(0, 1), (1, 0), (0, 2), (2, 3), (4, 1)], [[1, 3]],
                                    [0, 4, 4], surfaces=[0, 1, 2, 2, 1], hold_until=[0, 5, 5], speed=.4),
        "disconnected_control": run_case([(0, 0), (.6, 0)], [], [[1]], [0], horizon=2.),
    }


if __name__ == "__main__":
    print(json.dumps(benchmarks(), indent=2, allow_nan=False))
