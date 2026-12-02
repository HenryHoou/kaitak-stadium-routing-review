import json
import sqlite3
import zlib
from contextlib import closing

import numpy as np
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from m2_service import arrival_replays


@pytest.fixture
def history(tmp_path, monkeypatch):
    run = tmp_path / "run"
    run.mkdir()
    path = run / "arrival-replay.sqlite"
    with closing(sqlite3.connect(path)) as db:
        db.executescript("""
            CREATE TABLE people(id INTEGER PRIMARY KEY, info TEXT);
            CREATE TABLE meta(info TEXT);
            CREATE TABLE events(person INTEGER, t REAL, kind TEXT, info TEXT);
            CREATE TABLE frames(t REAL PRIMARY KEY, positions BLOB, states BLOB);
            INSERT INTO meta VALUES ('{}');
            INSERT INTO people VALUES (0,'{}'), (1,'{}');
            INSERT INTO events VALUES (0,7,'facility_queue','{}');
            INSERT INTO events VALUES (0,10,'relocation','{"distance_m":2.0,"source":1,"target":2}');
        """)
        db.execute("INSERT INTO frames VALUES (0,?,?)",
                   (zlib.compress(np.zeros((2, 3), dtype="<f4").tobytes()), zlib.compress(bytes([1, 1]))))
        db.commit()
    monkeypatch.setattr(arrival_replays, "ROOT", tmp_path)
    app = FastAPI()
    app.include_router(arrival_replays.router)
    with TestClient(app) as client:
        key, = arrival_replays.catalogue()
        yield client, f"/api/assembly-arrivals/{key}/people", path


@pytest.mark.parametrize("database_complete", [False, True])
def test_relocation_log_uses_one_authoritative_source(history, database_complete):
    client, route, path = history
    with closing(sqlite3.connect(path)) as db:
        db.execute("UPDATE meta SET info=?", (json.dumps({"relocation_event_log_complete": database_complete}),))
        db.commit()
    # Old exports can have a partial event table. The sidecar also contains
    # one event for a different spectator and a second move absent in SQLite.
    np.savez(path.parent / "relocations.npz", person=[0, 1, 0], time_s=[10, 13, 5],
             source=[1, 2, 3], target=[2, 3, 1], distance_m=[2, 3, 4])
    response = client.get(route + "/0")
    response.raise_for_status()
    row = response.json()
    assert row["relocation_history_complete"] is True
    assert row["samples"] == [[0, 0, 0, 0, 1]]
    expected = [(7, "facility_queue"), (10, "relocation")]
    if not database_complete:
        expected.insert(0, (5, "relocation"))
    assert [(e["t"], e["kind"]) for e in row["events"]] == expected
    assert row["events"][-1] == dict(kind="relocation", t=10, source=1, target=2, distance_m=2.0)


def test_legacy_recording_without_sidecar_marks_history_incomplete(history):
    client, route, _ = history
    row = client.get(route + "/1").json()
    assert row["events"] == []
    assert row["relocation_history_complete"] is False


def test_partial_legacy_sidecar_does_not_authorize_a_walking_trail(history):
    client, route, path = history
    np.savez(path.parent / "relocations.npz", person=[0], time_s=[5.], distance_m=[1.], source=[0], target=[1])
    (path.parent / "result.json").write_text('{"assisted_recoveries": 2}')
    row = client.get(route + "/0").json()
    assert row["relocation_history_complete"] is False
    assert any(e["t"] == 10 for e in row["events"])
