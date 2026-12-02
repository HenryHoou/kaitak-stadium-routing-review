import json
import sqlite3
import zlib

import numpy as np
import pytest

pytest.importorskip("numba")
from sim_review import recording
from sim_review.metered_exits import departure_queues
from sim_review.run_final import transport_outcome


def test_unserved_assignment_does_not_block_other_spectators():
    ready = np.array([0., 3., 2., 4., 1.])
    anchor = np.array([0, 0, 0, 1, -1])
    assigned = np.array([1, 0, 0, 0, 1])
    fields = np.array([[0., 5.], [3., np.inf]])
    queues = departure_queues(ready, anchor, [[1], []], assigned, fields)
    assert [list(q) for q in queues] == [[2, 1], []]
    np.testing.assert_equal(ready, [np.inf, 3., 2., np.inf, 1.])
    outcome = transport_outcome(np.array([np.nan, 5., 6.]), unreachable=1)
    assert outcome["stop_reason"] == "all_reachable_arrived"
    assert not outcome["completed"] and outcome["t100_s"] is None


def test_replay_preserves_unserved_identity_and_position(tmp_path, monkeypatch):
    atlas = {"vertical_datum_m": 0., "model_units_per_metre": 1.}
    (tmp_path / "Arrival-event-north_end-area-atlas.json").write_text(json.dumps(atlas))
    monkeypatch.setattr(recording, "MODEL", tmp_path)
    dest = tmp_path / "recording"
    writer = recording.Recording([{"seat_id": "A"}, {"seat_id": "B"}], [0, 1], atlas, dest)
    writer.set_unreachable([False, True])
    admitted = np.array([0., np.inf])
    writer.frame(10., np.zeros((2, 3)), admitted, np.array([9., np.nan]))
    writer.finish(dict(people=2, arrived=1), [], admitted)
    with sqlite3.connect(dest / "arrival-replay.sqlite") as db:
        assert list(zlib.decompress(db.execute("SELECT states FROM frames").fetchone()[0])) == [3, 4]
        info = json.loads(db.execute("SELECT info FROM people WHERE id=1").fetchone()[0])
        assert info["route_status"] == "unreachable" and info["admitted_s"] is None
    assert not json.loads((dest / "result.json").read_text())["all_arrived"]
