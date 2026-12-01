import numpy as np
import pytest

pytest.importorskip("numba")
pytest.importorskip("scipy")
from sim_review.run_final import transport_outcome


def test_transport_milestones_use_every_spectator():
    arrivals = np.arange(10, dtype=float)
    arrivals[[2, 4]] = np.nan
    assert transport_outcome(arrivals) == {
        "arrived": 8, "completed": False, "stop_reason": "time_limit",
        "t90_s": None, "t100_s": None,
    }
    arrivals[2] = 22.25
    assert transport_outcome(arrivals)["t90_s"] == 22.25
    assert transport_outcome(arrivals)["t100_s"] is None
    arrivals[4] = 19.75
    assert transport_outcome(arrivals) == {
        "arrived": 10, "completed": True, "stop_reason": "all_arrived",
        "t90_s": 19.75, "t100_s": 22.25,
    }
