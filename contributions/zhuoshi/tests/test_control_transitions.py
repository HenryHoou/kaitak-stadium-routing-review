from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from fastapi.testclient import TestClient

from m2_service import app as service
from testbed.runner import HttpLink


@pytest.fixture
def live(monkeypatch):
    hub = service.Hub()
    collections = ("runs", "readings", "states", "guidance", "facility_events", "evaluations", "rejects")
    db = SimpleNamespace(**{name: AsyncMock() for name in collections})
    db.runs.find_one.return_value = None
    hub.publish = AsyncMock()
    monkeypatch.setattr(service, "db", db)
    monkeypatch.setattr(service, "hub", hub)
    client = TestClient(service.app)
    try:
        response = client.post("/api/runs", json={"launch": False, "approval": "manual"})
        response.raise_for_status()
        yield client, hub, db, response.json()["run_id"]
    finally:
        client.close()


def reading(run_id, seq, t_s):
    return dict(run_id=run_id, seq=seq, t_s=t_s, ts="2026-12-01T10:00:00+08:00",
                source="test", zone_counts=[], line_counts=[])


def pending_after_closure(client, hub, run_id):
    gate = hub.venue.gates[0]
    client.put(f"/api/facilities/{gate}", json={"status": "closed"}).raise_for_status()
    response = client.post("/api/readings", json=reading(run_id, 0, 5))
    response.raise_for_status()
    proposal_id = response.json()["state"]["pending_guidance"]
    return hub.session.guidance[proposal_id]


def test_gate_change_withdraws_pending_plan_before_another_reading(live):
    client, hub, db, run_id = live
    proposal = pending_after_closure(client, hub, run_id)
    target = proposal["messages"][0]["gate_id"]
    decision_url = f"/api/guidance/{proposal['id']}/decision"
    client.put(f"/api/facilities/{target}", json={"status": "closed"}).raise_for_status()
    saved = db.guidance.replace_one.await_args.args[1]
    assert (saved["id"], saved["status"]) == (proposal["id"], "superseded")
    state = client.get("/api/state").json()["state"]
    assert state["pending_guidance"] is None and state["facilities"][target] == "closed"
    assert not set(state["displays"].values()).intersection(hub.session.closed)
    calls = db.guidance.replace_one.await_count
    assert client.post(decision_url, json={"action": "approve"}).status_code == 409
    assert db.guidance.replace_one.await_count == calls
    assert not hub.session.actuation()["displays"]

    next_state = client.post("/api/readings", json=reading(run_id, 1, 10)).json()["state"]
    new_id = next_state["pending_guidance"]
    assert new_id and new_id != proposal["id"]
    # A duplicate gate report does not invalidate a current proposal.
    client.put(f"/api/facilities/{target}", json={"status": "closed"}).raise_for_status()
    response = client.post(f"/api/guidance/{new_id}/decision", json={"action": "approve"})
    response.raise_for_status()
    approved = hub.session.actuation()["displays"]
    assert approved and not set(approved.values()).intersection(hub.session.closed)
    new_target = next(iter(approved.values()))
    client.put(f"/api/facilities/{new_target}", json={"status": "closed"}).raise_for_status()
    assert new_target not in hub.session.actuation()["displays"].values()


@pytest.mark.parametrize("end", ["stop", "result"])
def test_ended_run_rejects_late_writes(live, end):
    client, hub, db, run_id = live
    proposal = pending_after_closure(client, hub, run_id)
    client.post(f"/api/runs/{run_id}/{end}", json={"completed": True}).raise_for_status()
    state = client.get("/api/state").json()
    actuation = hub.session.actuation()
    assert state["run"] is None and state["state"]["pending_guidance"] is None
    assert hub.session.guidance[proposal["id"]]["status"] == "superseded"
    for collection in vars(db).values():
        collection.reset_mock()
    hub.publish.reset_mock()
    responses = (
        client.put(f"/api/facilities/{hub.venue.gates[0]}", json={"status": "open"}),
        client.post(f"/api/guidance/{proposal['id']}/decision", json={"action": "approve"}),
        client.post("/api/readings", json=reading(run_id, 1, 10)),
        client.post(f"/api/runs/{run_id}/evaluation", json={"seq": 1}),
        client.post(f"/api/runs/{run_id}/evaluation", json={"seq": 1, "tracks": {}}),
        client.post(f"/api/runs/{run_id}/result", json={"completed": False}),
    )
    assert all(r.status_code == 409 for r in responses)
    assert client.get("/api/state").json() == state
    assert hub.session.actuation() == actuation and hub.replay is None
    assert all(not collection.mock_calls for collection in vars(db).values())
    hub.publish.assert_not_awaited()


def test_past_reading_leaves_sequence_and_estimator_unchanged(live):
    client, hub, db, run_id = live
    client.post("/api/readings", json=reading(run_id, 0, 10)).raise_for_status()
    before = client.get("/api/state").json()
    hub.publish.reset_mock()
    response = client.post("/api/readings", json=reading(run_id, 1, 5))
    assert response.status_code == 422 and "time" in response.json()["detail"]
    assert client.get("/api/state").json() == before
    assert (hub.session.seq, hub.session.t, hub.session.est.t) == (0, 10, 10)
    assert db.readings.insert_one.await_count == db.states.insert_one.await_count == 1
    db.rejects.insert_one.assert_awaited_once()
    hub.publish.assert_not_awaited()
    client.post("/api/readings", json=reading(run_id, 1, 15)).raise_for_status()


def test_prior_testbed_cannot_change_the_next_runs_facilities(live):
    import httpx

    client, hub, db, old_id = live
    gate = hub.venue.gates[0]
    client.post("/api/runs", json={"launch": False}).raise_for_status()
    hub.publish.reset_mock()
    old_link = HttpLink("http://testserver", old_id)
    old_link.c.close()
    old_link.c = client
    with pytest.raises(httpx.HTTPStatusError) as caught:
        old_link.set_facility(gate, "closed")
    assert caught.value.response.status_code == 409
    assert not hub.session.closed
    db.facility_events.insert_one.assert_not_awaited()
    hub.publish.assert_not_awaited()
