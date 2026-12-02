"""Full-venue floor routing on synthetic graphs, with no course data dependency."""
import numpy as np
import pytest

pytest.importorskip("numba")
pytest.importorskip("scipy")

from sim_review.run_final import CELL_LIMIT, occupancy_grid, open_floor_step, retreat_option, space
from sim_review.step_transfers import settle


def fork(reverse=True, portal=False):
    # Node 0 has two possible exits. An intervening cell on 0->1 is full.
    xy = np.array([[0., 0.], [1.8, 0.], [0., 1.8], [0., 2.4]], dtype="f4")
    z = np.zeros(len(xy), dtype="f4")
    grid, origin = occupancy_grid(xy, z)
    grid[space(0., 0., 0., origin)] = 1
    grid[space(.6, 0., 0., origin)] = CELL_LIMIT
    return dict(
        xy=xy, z=z, areas=np.array([0, 1, 2, 2]), ptr=np.array([0, 2, 3, 4, 4]),
        idx=np.array([1, 2, 0 if reverse else 3, 3]), cost=np.array([1.44, 1.44, 1.44, .48]),
        portal=np.array([portal, False, False, False]), grid=grid, origin=origin, pitch_start=len(xy),
    )


FIELD = np.array([1.44, 0., .48, 0.])


@pytest.mark.parametrize("reverse, retrying, chosen", [
    (True, False, 1),    # First allow an ordinary transfer.
    (True, True, 2),     # A fast walker was rejected at the start.
    (False, False, 2),   # A long one-way edge must be checked before entry.
])
def test_floor_choice_at_start(reverse, retrying, chosen):
    assert open_floor_step(0, 0, 1, -1, FIELD, **fork(reverse), retrying=retrying) == chosen


@pytest.mark.parametrize("reverse, portal, budget, chosen, distance", [
    (True, False, .5, 2, .2),     # Slow walker already covered .2 m.
    (True, False, .25, 1, 0.),    # Only .1 m of walking budget remains.
    (False, False, .5, 1, 0.),    # Prohibit retreat on a one-way edge.
    (True, True, .5, 1, 0.),      # Prohibit retreat across a facility edge.
])
def test_rejected_partial_step_can_only_retrace_a_budgeted_reversible_segment(
        reverse, portal, budget, chosen, distance):
    graph = fork(reverse, portal)
    fraction = .2 / float(graph["xy"][1, 0])
    node, walked = retreat_option(0, 0, 1, -1, fraction, .2, 0., 0., .4, budget,
                                  FIELD, **graph, base_n=4)
    assert node == chosen
    assert walked == pytest.approx(distance)


def test_diagonal_neighbour_can_use_a_vacancy_created_this_round():
    # Both axes move just one cell, but the x boundary is crossed first.
    xy = np.array([[.24, 0.], [.78, .42], [.24, .6], [1.2, 0.]], dtype="f4")
    z = np.zeros(len(xy), dtype="f4")
    grid, origin = occupancy_grid(xy, z)
    start = space(*xy[0], 0., origin)
    middle = space(.6, 0., 0., origin)
    outward = space(*xy[3], 0., origin)
    grid[start] = 1
    grid[middle] = CELL_LIMIT
    chosen = open_floor_step(
        0, 0, 1, -1, np.array([1.5, 0., 1., 0.]), xy, z, np.zeros(4, dtype=int),
        np.array([0, 2, 2, 3, 3]), np.array([1, 2, 1]), np.array([.55, .48, 1.]),
        np.zeros(3, dtype=bool), grid, origin, len(xy), False,
    )
    assert chosen == 1
    keys = np.array([np.ravel_multi_index(cell, grid.shape) for cell in (start, middle, outward)])
    accepted = settle(keys[[0, 1, 1]], keys[[1, 2, 2]], grid.reshape(-1), CELL_LIMIT)
    assert accepted.all()
    assert (grid[start], grid[middle], grid[outward]) == (0, 1, 2)


def test_partial_retreat_observes_the_reverse_edges_own_duration():
    graph = fork()
    graph["cost"][2] = 9.  # Edge 1 -> 0 takes 9 seconds in this direction.
    fraction = .2 / float(graph["xy"][1,0])
    args = (0, 0, 1, -1, fraction, .2, 0., 0., .4)
    # Walking-speed budget alone would allow the 0.2 m retreat in 0.5 s.
    # Its registered time is 9 * (0.2/1.8) = 1 second.
    assert retreat_option(*args, .5, FIELD, **graph, base_n=4) == (1, 0.)
    chosen, walked = retreat_option(*args, 1.01, FIELD, **graph, base_n=4)
    assert chosen == 2 and walked == pytest.approx(.2)
