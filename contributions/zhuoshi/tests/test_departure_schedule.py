import numpy as np
import pytest

from sim_review.assisted_wave import departure_scenario, releases


def test_waves_match_the_published_schedule():
    people = [{} for _ in range(45000)]
    times, metadata = departure_scenario(people, "waves")
    np.testing.assert_array_equal(times, releases(len(people)))
    assert np.count_nonzero(times <= 900) == 33750
    assert metadata["departure_schedule"] == "waves"
    assert "departure_policy" not in metadata


def test_at_end_makes_every_spectator_eligible_immediately():
    times, metadata = departure_scenario([{}, {"release_s": 999}], "at-end")
    np.testing.assert_array_equal(times, [0, 0])
    assert metadata["release_window_s"] == 0
    assert "departure_policy" not in metadata


def test_prepared_uses_each_persons_time_in_record_order():
    times, metadata = departure_scenario([{"release_s": t} for t in [18.75, 0, 12]], "prepared")
    np.testing.assert_array_equal(times, [18.75, 0, 12])
    assert metadata["release_window_s"] == 18.75
    assert metadata["departure_schedule"] == "prepared"
    assert "departure_policy" not in metadata


@pytest.mark.parametrize("person", [{}, {"release_s": None}, {"release_s": -0.1},
                                     {"release_s": np.nan}, {"release_s": np.inf},
                                     {"release_s": True}, {"release_s": "12"}])
def test_prepared_rejects_invalid_times(person):
    with pytest.raises(ValueError, match="release_s"):
        departure_scenario([person], "prepared")


def test_unknown_schedule_is_rejected():
    with pytest.raises(ValueError, match="Unknown departure schedule"):
        departure_scenario([], "other")
