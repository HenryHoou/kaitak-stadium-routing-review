import pytest

from sim_review.event_benchmark import dashboard_panel


def report(t, outside, crossed):
    return dict(people=20, graph_registration_sha256="graph", boundary={"source_sha256": "model"},
                deadline=dict(time_s=t, admitted_currently_outside=outside, observed_boundary_exits=crossed))


def test_dashboard_keeps_snapshot_and_first_crossings_separate():
    panel = dashboard_panel(report(900, 14, 16), report(2400, 12, 11))
    assert [(m["t_s"], m["outside_now"], m["observed_first_exits"]) for m in panel["milestones"]] == [
        (900, 14, 16), (2400, 12, 11)]


def test_dashboard_rejects_mixed_geometry_or_mistimed_checkpoints():
    stadium = report(900, 1, 1)
    with pytest.raises(ValueError, match="2400"):
        dashboard_panel(stadium, report(900, 1, 1))
    precinct = report(2400, 2, 2)
    precinct["boundary"]["source_sha256"] = "other"
    with pytest.raises(ValueError, match="same population and model"):
        dashboard_panel(stadium, precinct)
