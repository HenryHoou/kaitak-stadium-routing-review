import json
import sqlite3
import zlib

import numpy as np
import pytest

from sim_review.stadium_exit_audit import audit, summarize


def inside(x, y):
    return x <= 0


def frame(t, x, states):
    return t, np.column_stack((x, np.zeros((len(x), 2)))), np.array(states, np.uint8)


def test_crossings_are_unique_and_exclude_unobserved_admission_transfers():
    # Second spectator first appears outside at admission. Third never enters
    # the walking kernel. First spectator re-enters then leaves a second time.
    frames = [frame(0, [-1, -2, -1], [1, 0, 4]), frame(10, [1, 2, -1], [1, 1, 4]),
              frame(20, [-1, 4, -1], [1, 3, 4]), frame(30, [2, 4, -1], [3, 3, 4])]
    result = summarize(frames, [0, 5, 15], [0, 8, None], inside, 20, 80)
    sample = result["deadline"]
    assert sample["observed_boundary_exits"] == 1
    assert sample["observed_boundary_exit_fraction"] == pytest.approx(1 / 3)
    assert sample["observed_outside_without_inside_pair"] == 1
    assert sample["currently_inside_after_observed_exit"] == 1
    assert sample["currently_outside_after_observed_exit"] == 0
    assert sample["scheduled"] == 3 and sample["admitted"] == 2
    assert sample["transport_arrivals"] == 1
    assert result["last"]["observed_boundary_exits"] == 1
    assert result["last"]["ever_observed_reentry"] == 1
    assert result["first_sample_at_80_percent_s"] is None


def test_distinguishes_cumulative_crossings_from_cleared_population():
    frames = [frame(0, [-1, -2], [1, 1]), frame(10, [1, -2], [1, 1]),
              frame(20, [-2, 1], [1, 3]), frame(30, [1, 1], [3, 3])]
    result = summarize(frames, [0, 0], [0, 0], inside, 20, 100)
    assert result["first_sample_at_100_percent_s"] == 20
    assert result["target_ever_crossed_by_deadline"]
    assert not result["target_currently_outside_at_deadline"]
    assert result["first_sample_all_simultaneously_outside_after_observed_exit_s"] == 30


def test_t80_rounds_up_and_preserves_full_denominator():
    frames = [frame(0, [-1] * 6, [1] * 6), frame(10, [1] * 4 + [-1] * 2, [1] * 6),
              frame(20, [1] * 5 + [-1], [1] * 5 + [3])]
    result = summarize(frames, [0] * 6, [0] * 6, inside, 10, 80)
    assert result["required"] == 5
    assert result["first_sample_at_80_percent_s"] == 20
    assert result["last"]["transport_arrivals_inside_boundary"] == 1
    assert result["first_sample_at_100_percent_s"] is None


def test_missing_exact_deadline_and_inconsistent_active_state():
    with pytest.raises(ValueError, match="deadline"):
        summarize([frame(0, [1], [0])], [0], [10], inside, 25, 100)
    with pytest.raises(ValueError, match="Admission timestamps"):
        summarize([frame(0, [1], [1])], [0], [10], inside, 0, 80)
    with pytest.raises(ValueError, match="gap exceeds"):
        summarize([frame(0, [-1], [1]), frame(20, [1], [3])], [0], [0], inside, 20, 100, 10)


def test_unassisted_replay_required_and_terminal_position_is_classified(tmp_path):
    class Boundary:
        registration = {"source": "test"}
        inside = staticmethod(inside)

    meta = dict(people=1, direction="outbound", relocation_enabled=False, relocation_event_log_complete=True,
                model_units_per_metre=1.)
    path = tmp_path / "arrival-replay.sqlite"
    with sqlite3.connect(path) as db:
        db.executescript("CREATE TABLE frames(t, positions, states); CREATE TABLE meta(info);"
                         "CREATE TABLE people(id, info); CREATE TABLE events(kind);")
        db.execute("INSERT INTO meta VALUES (?)", (json.dumps(meta),))
        db.execute("INSERT INTO people VALUES (0,?)", (json.dumps(dict(admitted_s=0, release_s=0)),))
        for t, xyz, state in (frame(0, [-1], [1]), frame(10, [3], [3])):
            db.execute("INSERT INTO frames VALUES (?,?,?)", (t, zlib.compress(xyz.astype("<f4").tobytes()),
                                                            zlib.compress(state.tobytes())))
    assert audit(tmp_path, Boundary(), 10, 100)["first_sample_at_100_percent_s"] == 10
    Boundary.registration["model_units_per_metre"] = 2.
    with pytest.raises(ValueError, match="coordinate scales"):
        audit(tmp_path, Boundary(), 10, 100)
    with sqlite3.connect(path) as db:
        db.execute("INSERT INTO events VALUES ('relocation')")
    with pytest.raises(ValueError, match="disabled relocation"):
        audit(tmp_path, Boundary(), 10, 100)
