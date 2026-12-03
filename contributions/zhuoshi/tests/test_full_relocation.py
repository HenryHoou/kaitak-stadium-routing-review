"""Checks for paired full-venue runs and their individual relocation events."""
import json
import runpy
import sqlite3
import sys
from contextlib import closing

import numpy as np
import pytest

numba = pytest.importorskip("numba")
pytest.importorskip("scipy")

from sim_review import destinations, paths, recording, run_final


def test_cli_only_switches_relocation(tmp_path, monkeypatch):
    inputs = tmp_path / "prepared.sqlite"
    inputs.touch()
    (tmp_path / "remaining-time.npy").touch()
    monkeypatch.setattr(paths, "DEMAND", inputs)
    monkeypatch.setattr(paths, "CACHE", tmp_path)
    monkeypatch.setattr(destinations, "verify_registration", lambda cache: None)
    monkeypatch.setattr(numba, "set_num_threads", lambda value: None)
    calls = []
    monkeypatch.setattr(run_final, "main", lambda **kwargs: calls.append(kwargs))

    for arguments in ([], ["--relocation", "on"], ["--relocation", "off"],
                      ["--relocation", "off", "--departure", "prepared"],
                      ["--relocation", "off", "--departure", "at-end"],
                      ["--relocation", "off", "--routing", "static"]):
        monkeypatch.setattr(sys, "argv", ["sim_review", "--minutes", "4", *arguments])
        runpy.run_module("sim_review.__main__", run_name="__main__")

    default, enabled, disabled, prepared, prompt, static = calls
    assert default == enabled
    assert enabled == dict(disabled, relocation_enabled=True)
    assert disabled == dict(adaptive=True, quick_seconds=240, metered=True, steer=True,
                            assisted=True, record_assisted=True, relocation_enabled=False,
                            departure="waves", dynamic_routing=True)
    assert prepared == dict(disabled, departure="prepared")
    assert prompt == dict(disabled, departure="at-end")
    assert static == dict(disabled, dynamic_routing=False)


@pytest.mark.parametrize("moves", [
    [],
    [(1., 10., 12., 19., 2.5), (0., 15., 2., 4., 1.25), (1., 20., 19., 22., 4.)],
])
def test_relocation_event_round_trip(tmp_path, monkeypatch, moves):
    atlas = {"vertical_datum_m": 0., "model_units_per_metre": 2.}
    (tmp_path / "Arrival-event-north_end-area-atlas.json").write_text(json.dumps(atlas))
    monkeypatch.setattr(recording, "MODEL", tmp_path)
    dest = tmp_path / "recording"
    writer = recording.Recording([{"seat_id": "a"}, {"seat_id": "b"}], [0, 0], atlas, dest)
    (dest / "boundary-milestones.json").write_text("{}")
    writer.finish(dict(people=2, arrived=0, relocations=len(moves)),
                  recording.relocation_events(np.asarray(moves).reshape(-1, 5)), np.zeros(2))
    assert not (dest / "boundary-milestones.json").exists()

    with closing(sqlite3.connect(dest / "arrival-replay.sqlite")) as db:
        for person in (0, 1):
            rows = db.execute("SELECT t, kind, info FROM events WHERE person=? ORDER BY t, rowid",
                              (person,)).fetchall()
            expected = [(t, "relocation", dict(source=int(source), target=int(target), distance_m=d))
                        for p, t, source, target, d in moves if p == person]
            assert [(t, kind, json.loads(info)) for t, kind, info in rows] == expected
    assert json.loads((dest / "result.json").read_text())["assisted_recoveries"] == len(moves)
