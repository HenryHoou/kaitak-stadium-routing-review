"""Speed and registered travel time on synthetic walk edges."""
import numpy as np
import pytest

pytest.importorskip("numba")
pytest.importorskip("scipy")

from sim_review.benchmark_movement import run_case, slow_slope_detour


@pytest.mark.parametrize("step", [.25, .5, 1.])
def test_rerouted_walker_observes_selected_edges_travel_time(step):
    # Two held walkers fill the intermediate grid cell on the short one-way
    # crossing. The walker must take the 2 m sloping alternative registered
    # at 0.5 m/s. Both routes terminate at valid receiving nodes.
    result = slow_slope_detour(step)
    assert result["retargets"] == 1 and result["arrived"] == 3
    assert result["first_arrival_s"] == pytest.approx(4.)


def test_solitary_walker_gets_free_speed_and_shared_bin_keeps_density_law():
    from sim_review.run_final import speed_in_bins
    occupancy = np.array([1, 2, 4, 10, 50])
    speeds = speed_in_bins(occupancy)
    expected = 1.25 * np.clip(1 - np.exp(-1.913 * (2.25 / occupancy[1:] - 1 / 5.4)), .35, 1.)
    assert speeds[0] == pytest.approx(1.25)
    np.testing.assert_allclose(speeds[1:], expected)
    result = run_case([(0,0,0), (0,3,4)], [(0,1)], [[1]], [0], speed=speeds[0])
    assert result["clearance_s"] == pytest.approx(4.)
