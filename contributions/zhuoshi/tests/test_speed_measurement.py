import numpy as np
import pytest

pytest.importorskip("numba")
from sim_review.benchmark_movement import run_case
from sim_review.run_final import measure_step, occupancy_grid, slide_on_floor, space, speed_summary


def test_empty_corridor_measures_actual_distance_and_partial_last_step():
    result = run_case([(0,0), (1.2,0)], [(0,1)], [[1]], [0], speed=1.25)
    metrics = result["speed_measurement"]
    assert metrics["active_person_s"] == pytest.approx(.96)
    assert metrics["walked_path_m"] == pytest.approx(1.2)
    assert metrics["mean_realized_path_m_s"] == pytest.approx(1.25)
    assert sum(metrics["unused_route_time_person_s"].values()) == 0


def test_rejected_remainder_after_crossing_an_edge_is_counted_once():
    # The first walker spends 0.16 s on an edge, then finds the next cell full.
    result = run_case([(0,0), (.2,0), (.6,0)], [(0,1), (1,2)], [[2]], [0,2,2],
                      hold_until=[0.,2.,2.], horizon=.5, time_step=.5)
    metrics = result["speed_measurement"]
    wait = metrics["unused_route_time_person_s"]
    assert metrics["active_person_s"] == .5
    assert wait["edge_end_capacity"] == pytest.approx(.34)
    assert wait["missing_successor"] == 0
    assert metrics["walked_path_m"] == pytest.approx(.2)


def test_disconnected_route_reports_wait_separately_from_cell_capacity():
    metrics = run_case([(0,0), (.6,0)], [], [[1]], [0], horizon=1.)["speed_measurement"]
    assert metrics["step_path_speed_below_0_10_person_s"] == 1.
    assert metrics["unused_route_time_person_s"] == dict(
        edge_end_capacity=0., edge_interior_capacity=0., missing_successor=1.)


def test_empty_population_has_no_mean_speed():
    totals = np.zeros(5)
    measure_step(np.empty(0, dtype=int), np.empty(0), 0., .5, np.empty(0), np.empty(0), totals)
    assert speed_summary(totals, np.zeros(3))["mean_realized_path_m_s"] is None


def test_separation_with_zero_speed_budget_preserves_position_exactly():
    xy = np.array([[400.,0.], [400.6,0.]], dtype="f4")
    x = np.array([400.123450001])
    y = np.zeros(1)
    h = np.zeros(1)
    grid, origin = occupancy_grid(xy, np.zeros(2))
    grid[space(x[0],0.,0.,origin)] = 1
    travel = np.zeros(1)
    slide_on_floor(np.array([0]), x,y,h,np.zeros(1),np.zeros(1),np.zeros(1),np.zeros(1),
                   xy,np.zeros(2,dtype=int),np.array([0]),np.array([1]),grid,origin,travel)
    assert x[0] == 400.123450001 and travel[0] == 0.
