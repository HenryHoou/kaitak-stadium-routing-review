import json
import sqlite3
import zlib

import numpy as np
import pytest

from sim_review.audit_progress import audit


def recording(directory, embedded):
    population = 4
    (directory / "result.json").write_text(json.dumps({"assisted_recoveries": 2}))
    with sqlite3.connect(directory / "arrival-replay.sqlite") as db:
        db.executescript("CREATE TABLE meta(info); CREATE TABLE events(t,person,kind); "
                         "CREATE TABLE frames(t,positions,states)")
        meta = dict(people=population, relocation_event_log_complete=embedded,
                    relocation_event_timing="after_frame_at_same_time")
        db.execute("INSERT INTO meta VALUES (?)", (json.dumps(meta),))
        db.executemany("INSERT INTO events VALUES (?,?,?)", [(0, 0, "relocation"), (10, 1, "relocation")]
                       if embedded else [])
        for t, states, third_x in [(0, [1, 0, 1, 4], 0), (10, [1, 1, 1, 4], 2), (11, [1, 1, 3, 4], 3)]:
            xyz = np.zeros((population, 3), dtype="<f4")
            xyz[2, 0] = third_x
            db.execute("INSERT INTO frames VALUES (?,?,?)",
                       (t, zlib.compress(xyz.tobytes()), zlib.compress(bytes(states))))


@pytest.mark.parametrize("embedded", [True, False])
def test_net_speed_uses_person_seconds_and_excludes_jump_after_frame(tmp_path, embedded):
    recording(tmp_path, embedded)
    if not embedded:
        with pytest.raises(ValueError, match="complete relocation log"):
            audit(tmp_path)
        np.savez(tmp_path / "relocations.npz", person=[1, 0], time_s=[10., 0.])
    result = audit(tmp_path)
    assert result["frames"] == 3 and result["last_s"] == 11
    assert result["eligible_person_s"] == 11
    assert result["excluded_relocation_person_s"] == 11
    assert result["identical_endpoint_fraction"] == pytest.approx(1 / 11)
    assert result["net_speed_below_fraction"]["0.1"] == pytest.approx(1 / 11)
    short = audit(tmp_path, until=10.5)
    assert short["last_s"] == 10 and short["relocation_events"] == 1 and short["eligible_person_s"] == 10
