import json
import sqlite3

import pytest

from m2_service import arrival_replays


def test_catalogue_finds_generated_archived_and_legacy_runs(tmp_path, monkeypatch):
    package = tmp_path / "contributions" / "zhuoshi"
    legacy = package.parent / "zhuoshi-runs" / "assembly-arrivals"
    custom = tmp_path / "external"
    roots = (legacy, package / "recordings", package / "runs" / "assembly-arrivals",
             tmp_path / "recordings", tmp_path / "runs" / "assembly-arrivals", custom)
    files = []
    for directory in roots:
        recording = directory / "example" / "arrival-replay.sqlite"
        recording.parent.mkdir(parents=True)
        recording.touch()
        files.append(recording)

    monkeypatch.setattr(arrival_replays, "PACKAGE_ROOT", package)
    monkeypatch.setattr(arrival_replays, "DEFAULT_ROOT", legacy)
    monkeypatch.setattr(arrival_replays, "ROOT", legacy)
    assert set(arrival_replays.catalogue().values()) == set(files[:-1])

    monkeypatch.setattr(arrival_replays, "ROOT", custom)
    assert set(arrival_replays.catalogue().values()) == {files[-1]}


@pytest.fixture
def archive(tmp_path, monkeypatch):
    with sqlite3.connect(tmp_path / "arrival-replay.sqlite") as db:
        db.executescript("CREATE TABLE meta(info TEXT); CREATE TABLE frames(t REAL PRIMARY KEY);")
        db.execute("INSERT INTO meta VALUES (?)", (json.dumps({"people": 10}),))
        db.executemany("INSERT INTO frames VALUES (?)", [(0,), (900,), (2400,)])
    monkeypatch.setattr(arrival_replays, "ROOT", tmp_path)
    return tmp_path / "boundary-milestones.json"


def test_catalogue_loads_optional_milestones_in_frame_order(archive):
    assert arrival_replays.list_runs()[0]["boundary_milestones"] == []
    stadium = dict(t_s=900, label="Stadium exterior", outside_now=4, observed_first_exits=3)
    park = dict(t_s=2400, label="Sports park exterior", outside_now=3, observed_first_exits=5)
    archive.write_text(json.dumps(dict(schema=1, people=10, milestones=[park, stadium])))
    assert arrival_replays.list_runs()[0]["boundary_milestones"] == [stadium, park]


@pytest.mark.parametrize("change", [
    {"people": 11}, {"schema": True}, {"milestones": None}, {"milestones": [None]},
    {"t_s": 20}, {"t_s": 2401}, {"t_s": -1}, {"t_s": float("nan")}, {"label": "  "},
    {"outside_now": True}, {"outside_now": -1}, {"observed_first_exits": 11},
])
def test_bad_sidecar_does_not_hide_playable_recording(archive, change):
    row = dict(t_s=900, label="Stadium exterior", outside_now=2, observed_first_exits=3)
    report = dict(schema=1, people=10, milestones=[row])
    (report if set(change) & report.keys() else row).update(change)
    archive.write_text(json.dumps(report))
    run, = arrival_replays.list_runs()
    assert run["last_t"] == 2400 and run["boundary_milestones"] == []


def test_unreadable_sidecar_does_not_hide_playable_recording(archive):
    archive.write_bytes(b"{")
    assert arrival_replays.list_runs()[0]["boundary_milestones"] == []
