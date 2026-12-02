import pytest
import numpy as np

pytest.importorskip("numba")
pytest.importorskip("scipy")
from sim_review.benchmark_movement import queue_bypass
from sim_review.run_final import DETOUR_STEPS, occupancy_grid, plan_floor_detour, space
from scipy.sparse import csr_matrix


@pytest.mark.parametrize("step", [.25, .5])
@pytest.mark.parametrize("bidirectional", [False, True])
def test_held_queue_can_be_passed_on_a_registered_uphill_cost_route(step, bidirectional):
    case = queue_bypass(step, bidirectional=bidirectional)
    assert case["local_detours_planned"] == 1
    assert case["people"] == 3 and case["arrived"] == 1
    # The other two people are held until t=20. The unheld spectator
    # observes 5 s of blockage and walks the bypass at no more than 1.25 m/s.
    assert 5 + 4.8/1.25 - 1e-6 <= case["first_arrival_s"] < 12
    assert case["max_cell_occupancy"] <= 2
    assert case["speed_measurement"]["max_step_budget_excess_m"] < 1e-6


@pytest.mark.parametrize("step", [.25, .5])
def test_reverse_edge_alone_cannot_repair_missing_bypass_direction(step):
    case = queue_bypass(step, bidirectional=True, open_bypass=False)
    assert case["local_detours_planned"] == 0
    assert case["arrived"] == 0


@pytest.mark.parametrize("restriction", ["facility", "other_surface", "too_many_steps", "occupied_bypass"])
def test_bypass_search_respects_its_local_floor_and_length_limits(restriction):
    count = DETOUR_STEPS + 2 if restriction == "too_many_steps" else 4
    xy = np.array([[0,0], [.6,0]] + [[0,.6*i] for i in range(1, count+1)], "f4")
    z = np.zeros(len(xy), "f4")
    grid, origin = occupancy_grid(xy, z)
    grid[space(.6,0,0.,origin)] = 2
    if restriction == "occupied_bypass":
        grid[space(0.,1.2,0.,origin)] = 2
    a = np.r_[0, 0, np.arange(2,len(xy)-1)]
    b = np.r_[1, 2, np.arange(3,len(xy))]
    graph = csr_matrix((np.ones(len(a)), (a,b)), shape=(len(xy),len(xy)))
    field = np.full(len(xy), 5., "f4")
    field[[0,1,-1]] = [2.,1.,0.]
    areas = np.zeros(len(xy), "i4")
    portals = np.zeros(graph.nnz, bool)
    if restriction == "facility":
        portals[graph.indptr[2]] = True
    elif restriction == "other_surface":
        areas[3] = 1
    route = np.zeros(DETOUR_STEPS+2, "i4")
    assert not plan_floor_detour(0,1,field,xy,z,areas,graph.indptr,graph.indices,portals,grid,origin,route)
    assert route[0] == 0
