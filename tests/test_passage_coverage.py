import numpy as np
import pytest
from shapely.geometry import box

from sim_review.passage_coverage import sampled_gate_zones, team_xy


class Boundary:
    def inside(self, x, y):
        return x <= 0


MATRIX = np.array([[1, 0, 0, 0], [0, 0, 1, 0], [0, -1, 0, 0], [0, 0, 0, 1]])


def test_team_registration_applies_bowl_offset_and_model_unit_scale():
    assert team_xy(2, 3, MATRIX, .5, (100, -35)) == (101, -33.5)


def test_gate_zone_evidence_requires_unique_floor_correct_active_samples():
    polygons = [box(-2, -1, 2, 1), box(-2, 2, 2, 4), box(-1, 2, 1, 4), box(-2, 5, 2, 7)]
    before = np.array([[-.4, 0, 10], [-.4, 3, 10], [-.4, 6, 18], [-.4, 6, 10], [-.4, 6, 10]])
    after = before.copy()
    after[:, 0] = .4
    state = np.array([1, 1, 1, 0, 3])
    report = sampled_gate_zones([(0, before, state), (10, after, state)], polygons, [10]*4,
                                MATRIX, 1, (0, 0), Boundary())
    assert report == dict(zones_with_active_sample_inside=1, zones_bracketing_observed_building_exit=1,
                          exact_distinct_exterior_apertures_traversed=None)


def test_missing_frame_is_never_used_to_bracket_an_exit():
    xyz = np.array([[0., 0., 10.]])
    frames = [(0, xyz, np.array([1])), (20, xyz, np.array([1]))]
    with pytest.raises(ValueError, match="interval"):
        sampled_gate_zones(frames, [box(-2, -1, 2, 1)], [10], MATRIX, 1, (0, 0), Boundary())
