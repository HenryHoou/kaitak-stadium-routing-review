"""Optional backend checks. Install requirements-jupedsim.txt to enable."""
import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import numpy as np
import pytest

pytest.importorskip("jupedsim")

from contracts.schemas import RunControl
from contracts.venue import M1_OUT, Venue
from testbed.micro_layout import MicroLayout
from testbed.offline import record_run
from testbed.replay import read_person
from testbed.criteria import compare_runs
from testbed.runner import HttpLink, run_scenario
from testbed.sample_venue import sample_venue
from testbed.verify import allocation, corridor, dynamic_exit


@pytest.fixture(scope="module")
def sample(tmp_path_factory):
    directory = tmp_path_factory.mktemp("venue") / "west-256"
    sample_venue(M1_OUT, directory, 256)
    return Venue(directory)


@pytest.mark.parametrize("case", [corridor, allocation, dynamic_exit])
def test_verification_cases(case):
    assert case()["passed"]


def test_censored_run_cannot_beat_an_earlier_baseline_t90(sample):
    base = dict(seed=1, people=256, exited=256, completed=True, t90_s=450,
                sim_time_s=600, over_threshold_zone_seconds=100)
    still_inside = dict(base, exited=150, completed=False, sim_time_s=1000, t90_s=None,
                        over_threshold_zone_seconds=20)
    result = compare_runs(still_inside, base, sample)
    assert result["passed"] is False and result["t90_change_s"] is None
    few_left = dict(base, exited=255, completed=False, t90_s=425, over_threshold_zone_seconds=80)
    assert compare_runs(few_left, base, sample)["passed"] is True


def test_field_profile_is_applied_only_when_supplied(sample, tmp_path):
    from testbed.microscopic import JuPedSimTestbed
    venue = Venue(sample.out_dir)
    profile = tmp_path/"observations.json"
    profile.write_text(json.dumps({"source":"synthetic unit test", "start_delay_s":[0],
                                   "free_speed_m_s":[1.23]}), encoding="utf-8")
    venue.manifest["files"]["calibration"] = str(profile)
    tb = JuPedSimTestbed(2, .5, venue)
    assert np.all(tb.speed == 1.23) and all(release == 0 for release, _ in tb.pending)


def test_direction_and_reset(sample):
    layout = MicroLayout(sample)
    index = 0
    mid = layout.starts[index] + layout.vectors[index] / 2
    x, y = layout.vectors[index]
    normal = np.array([-y, x]) / np.hypot(x, y) * layout.forward_sign[index] * 0.1
    a, b = np.array([mid - normal]), np.array([mid + normal])
    assert (0, index, True) in list(layout.observe(a, b))
    assert (0, index, False) in list(layout.observe(b, a))
    list(layout.observe(b, b))
    first = layout.line_batch()[index]
    assert first["forward"] == first["backward"] == 1
    assert layout.line_batch()[index]["forward"] == 0


@pytest.mark.parametrize("probability", [0.0, 1.0])
def test_paired_runs_conserve_people_and_respect_guidance(tmp_path, sample, probability):
    cfg = RunControl(backend="jupedsim", p_follow=probability, approval="auto", close_gate="L2-W-G-D")
    out = tmp_path / "run"
    result = record_run(cfg, sample, out)
    assert result["completed"] and result["exited"] == sum(result["exits_by_gate"].values()) == 256
    assert result["guided"] > 0 and result["true_compliance"] == probability
    records = [json.loads(line) for line in (out / "observations.jsonl").read_text().splitlines()]
    assert [r["t_s"] for r in records] == list(range(5, int(result["sim_time_s"]) + 1, 5))
    assert all(sum(r["true_counts"].values()) + r["exited"] == 256 for r in records)
    events = [e for r in records for e in r["events"]]
    exits = [e for e in events if e["type"] == "exit"]
    assert len({e["person"] for e in exits}) == 256
    assert not any(e["gate"] == cfg.close_gate and e["t_s"] > 120 for e in exits)
    assert any(e["type"] == "closure_reroute" for e in events)
    assert all(sample.zones[z["zone_id"]]["monitored"] for z in records[0]["zone_counts"])
    for person in (1, result["people"]):
        replay = read_person(out / "replay.sqlite", person)
        exit_event = next(e for e in exits if e["person"] == person-1)
        assert replay["samples"][0][0] == 0
        assert replay["samples"][-1][:4] == [exit_event["t_s"], *exit_event["xy"], 4]
        assert replay["gates"][replay["samples"][-1][4]] == exit_event["gate"]
        assert all(s[0] < exit_event["t_s"] for s in replay["samples"][:-1])
    with pytest.raises(IndexError):
        read_person(out / "replay.sqlite", 0)


def test_manual_approval_through_http_routes(sample, monkeypatch):
    # Exercise production FastAPI handlers and HttpLink. Replace only MongoDB I/O.
    from fastapi.testclient import TestClient
    from m2_service import app as service

    hub = service.Hub()
    hub.venue = sample
    monkeypatch.setattr(service, "hub", hub)
    collections = ("runs", "readings", "guidance", "states", "facility_events", "evaluations", "rejects")
    monkeypatch.setattr(service, "db", SimpleNamespace(**{name: AsyncMock() for name in collections}))
    cfg = RunControl(backend="jupedsim", launch=False, close_gate="L2-W-G-D", approval="manual", p_follow=1)
    client = TestClient(service.app)
    run = client.post("/api/runs", json=cfg.model_dump())
    run.raise_for_status()
    run_id = run.json()["run_id"]
    link = HttpLink("http://testserver", run_id)
    link.c.close()
    link.c = client
    approvals = []

    def approve(tb, state):
        if state["pending_guidance"] and not approvals:
            assert not tb.messages and not tb.exposed
            response = client.post(f"/api/guidance/{state['pending_guidance']}/decision", json={"action": "approve"})
            response.raise_for_status()
            approvals.append(response.json())

    try:
        result = run_scenario(cfg, link, run_id, sample, on_step=approve)
    finally:
        client.close()
    assert approvals and result["followed"] == result["guided"] > 0 and result["completed"]
    assert all(call.args[0]["source"] == "testbed:jupedsim" for call in service.db.readings.insert_one.await_args_list)
    assert all("true_counts" not in call.args[0] for call in service.db.readings.insert_one.await_args_list)


def test_archived_http_samples_are_idempotent_and_selectable(sample, tmp_path, monkeypatch):
    from fastapi.testclient import TestClient
    from m2_service import app as service, replays
    from testbed.microscopic import JuPedSimTestbed
    from testbed.tracks import frame

    hub = service.Hub()
    hub.venue = sample
    hub.run = {"run_id":"archive-test","config":RunControl(backend="jupedsim").model_dump(),"status":"running"}
    monkeypatch.setattr(service, "hub", hub)
    monkeypatch.setattr(service, "db", SimpleNamespace(evaluations=AsyncMock()))
    monkeypatch.setattr(service, "LIBRARY", tmp_path)
    monkeypatch.setattr(replays, "LIBRARY", tmp_path)
    monkeypatch.setenv("KAITAK_EXPERIMENT_DIR", str(tmp_path/"offline"))
    tb = JuPedSimTestbed(1, 0.5, sample)
    initial = frame(tb)
    for _ in range(5):
        tb.step()
    data = {"seq":0, "t_s":5, "initial_tracks":initial, "tracks":frame(tb), "events":tb.drain_events()}
    client = TestClient(service.app)
    try:
        for _ in range(2):
            client.post("/api/runs/archive-test/evaluation", json=data).raise_for_status()
        row, = client.get("/api/replays").json()
        reply = client.get(f"/api/replays/{row['key']}/people/256").json()
        assert row["people"] == 256 and reply["person"] == 256
        assert [s[0] for s in reply["samples"]] == [0,5]
        assert client.get(f"/api/replays/{row['key']}/people/257").status_code == 404
    finally:
        client.close()
        if hub.replay:
            hub.replay.close()

