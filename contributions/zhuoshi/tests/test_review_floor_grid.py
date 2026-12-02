import numpy as np
import pytest

shapely = pytest.importorskip("shapely")
from shapely.geometry import Polygon
from sim_review.floor_grid import covered_centers, covered_steps
from sim_review.floor_seams import overlap_steps


def test_flat_step_cannot_cut_an_unsampled_hole_in_a_scaled_floor():
    polygon = Polygon([(0, 0), (4, 0), (4, 4), (0, 4)],
                      holes=[[(1.8, 1.8), (2.2, 1.8), (2.2, 2.2), (1.8, 2.2)]])
    mask = covered_centers(polygon, np.ones((3, 3), bool), 0., 0., 1., 2.)
    assert mask.tolist() == [[True, True, False], [True, True, False], [False]*3]
    x, y = np.array([.5, 1.5, 1.5]), np.array([.5, .5, 1.5])
    assert covered_steps(polygon, x, y, [0, 0], [1, 2], 2.).tolist() == [True, False]


def test_overlapping_sheets_need_continuous_support_and_matching_height():
    polygon = Polygon([(0,0),(2,0),(2,2),(0,2)],
                      holes=[[(.9,.9),(1.1,.9),(1.1,1.1),(.9,1.1)]])
    xy = np.array([[.8,1.], [.2,.2], [1.6,.4], [1.2,1.], [.2,.2], [1.6,.4]])
    z = np.array([5.,5.,5.,5.,5.,12.])
    a,b = overlap_steps(polygon, xy, z, np.arange(3), np.arange(3,6))
    assert list(zip(a,b)) == [(1,4)]
