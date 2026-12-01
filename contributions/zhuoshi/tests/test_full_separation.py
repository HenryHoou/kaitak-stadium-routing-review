import numpy as np
import pytest

numba = pytest.importorskip("numba")
from sim_review.flow_model import group_index, separate


def step(x, person_ids):
    x = np.array(x, dtype=float)
    y = np.zeros_like(x)
    before = np.column_stack((x, y))
    bins = np.zeros(len(x), dtype=np.int64)
    starts, order = group_index(bins, 1)
    dx, dy = separate(x, y, bins, order, starts, bins, 0.7, 0.1, len(x), np.array(person_ids))
    after = np.column_stack((x, y))
    np.testing.assert_array_equal(after - before, np.column_stack((dx, dy)))
    return after


def test_overlapping_pair_separates_without_drifting_when_shuffled():
    forward = step([0, 0], [14, 22])
    backward = step([0, 0], [22, 14])
    assert np.linalg.norm(forward[0]) > 0
    np.testing.assert_array_equal(forward[0], -forward[1])
    np.testing.assert_array_equal(forward, backward[::-1])


def test_separation_uses_same_snapshot_at_each_thread_count():
    threads = numba.get_num_threads()
    try:
        # Only the first walker is within range of the second walker initially.
        # Reading an updated neighbour would change the second walker's result.
        for count in sorted({1, min(4, threads)}):
            numba.set_num_threads(count)
            actual = step([0, 0.6, 1.4], [3, 9, 15])
            np.testing.assert_allclose(actual, [[-0.05, 0], [0.65, 0], [1.4, 0]])
    finally:
        numba.set_num_threads(threads)
