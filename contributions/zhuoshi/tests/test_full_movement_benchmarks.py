import pytest

pytest.importorskip("numba")
pytest.importorskip("scipy")

from sim_review.benchmark_movement import benchmarks


@pytest.fixture(scope="module")
def results():
    return benchmarks()


@pytest.mark.parametrize("name, end, interior, missing, resumed, clearance", [
    ("free_corridor",        0, 0, 0, 0, 4.8),
    ("downstream_release",   4, 0, 0, 1, 2.96),
    ("merge",                2, 0, 0, 2, 1.46),
    ("opposing_exchange",    0, 0, 0, 0, .48),
    ("reversible_fork",      0, 1, 0, 1, 8.),
    ("disconnected_control", 0, 0, 4, 0, None),
])
def test_unassisted_kernel(results, name, end, interior, missing, resumed, clearance):
    case = results[name]
    assert case["movement_counts"] == dict(edge_end_capacity=end, edge_interior_capacity=interior,
                                           missing_successor=missing)
    assert case["resumed_after_wait"] == resumed
    assert case["blocked_attempts"] == end + interior
    if clearance is None:
        assert case["clearance_s"] is None and case["arrived"] == 0
    else:
        assert case["clearance_s"] == pytest.approx(clearance)
        assert case["arrived"] == case["people"]


def test_reroute_and_release(results):
    assert results["reversible_fork"]["retargets"] == 1
    assert results["downstream_release"]["first_arrival_s"] > 2.
    assert results["downstream_release"]["peak_waiting"] == 1
    assert results["downstream_release"]["sampled_waiting_person_s"] == 2.
    assert results["free_corridor_quarter_second"]["clearance_s"] == pytest.approx(results["free_corridor"]["clearance_s"])
    stream = results["same_direction_stream"]
    assert stream["arrived"] == stream["people"] == 12 and stream["max_cell_occupancy"] <= 2
