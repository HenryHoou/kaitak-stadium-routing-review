import pytest

pytest.importorskip("jupedsim")

from testbed.mobile_gate_trial import preferred_gate


def test_notice_offers_a_less_busy_nearby_exterior_gate():
    distances = {"initial": 8, "next": 10, "farther": 80}
    assert preferred_gate(distances, "initial", {"initial": 80, "next": 10, "farther": 0}, 4) == "next"
    assert preferred_gate(distances, "initial", {"initial": 12, "next": 10, "farther": 0}, 4) is None


def test_single_reachable_exterior_gate_has_no_alternative():
    assert preferred_gate({"only": 10}, "only", {"only": 150}, 4) is None
