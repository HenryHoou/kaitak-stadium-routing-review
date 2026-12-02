import numpy as np
import pytest

pytest.importorskip("scipy")
pytest.importorskip("numba")
from scipy.sparse import csr_matrix
from shapely.geometry import box, mapping
from shapely.ops import unary_union

from sim_review.audit_vertical_links import VerticalAudit
from sim_review.vertical_links import bowl_steps, escalators


def stacked_model():
    # Floor 2 sits directly under floor 1 in plan. Only floor 1 is high.
    low, high = box(-.3,-.3,.3,.3), box(1.7,-.3,2.3,.3)
    atlas = dict(model_units_per_metre=1., transfers=[], areas=[{"geometry": mapping(p)} for p in (low,high,high)])
    flight = dict(kind="stairs", id="synthetic", surface_ids=["flight"],
                  terminals=[dict(xy=[0,0]), dict(xy=[2,0])],
                  terminal_areas=[dict(geometry=mapping(low), reference_elevation_m=0.),
                                  dict(geometry=mapping(high), reference_elevation_m=3.)])
    vertical = dict(flights=[flight], surfaces=[dict(id="flight", geometry=mapping(box(-.3,-.3,2.3,.3)))])
    graph = dict(surf_id=np.array(["flat:0","flat:1","flat:2","flight"]),
                 cell_area=np.array([0,1,2,3,3]), off=np.array([0,1,2,3,5]))
    walk = dict(base_count=5, xy=np.array([[0,0],[2,0],[2,0],[.05,0],[1.95,0]], "f4"),
                z=np.array([0.,3.,0.,0.,3.]))
    return atlas, vertical, graph, walk


def adjacency(edges):
    a,b,p = zip(*edges)
    graph = csr_matrix((p,(a,b)), shape=(5,5), dtype=bool)
    return dict(ptr=graph.indptr, idx=graph.indices, portal=graph.data)


@pytest.mark.parametrize("upper, middle_links, expected", [
    (1, [(3,4),(4,3)], "verified_two_way_path"),
    (2, [(3,4),(4,3)], "one_verified_landing"),
    (1, [], "two_landings_no_verified_through_path"),
    (1, [(3,4)], "two_landings_no_verified_through_path"),
])
def test_stair_needs_two_height_supported_landings_and_a_reciprocal_path(upper,middle_links,expected):
    atlas, vertical, graph, walk = stacked_model()
    edges=[(0,3),(3,0),(upper,4),(4,upper)] + middle_links
    audit = VerticalAudit(atlas,vertical,graph,adjacency([(a,b,False) for a,b in edges]),walk)
    assert audit.classify(vertical["flights"][0]) == expected


@pytest.mark.parametrize("direction, expected", [((1,0),"verified_downhill_portal"),
                                                  ((0,1),"uphill_only_observed"),
                                                  ((2,0),"no_verified_downhill_portal")])
def test_escalator_audit_uses_direction_and_height(direction, expected):
    atlas, vertical, graph, walk = stacked_model()
    flight = vertical["flights"][0]
    flight["kind"] = "escalator"
    audit = VerticalAudit(atlas,vertical,graph,adjacency([(*direction,True)]),walk)
    assert audit.classify(flight) == expected


@pytest.mark.parametrize("defect, status", [(None,"registered_downhill"),
                                           ("wrong_level","no_supported_landing_pair"),
                                           ("gap","no_supported_ride_segment"),
                                           ("missing_geometry","insufficient_terminal_evidence")])
def test_builder_only_adds_a_supported_downhill_ride(defect,status):
    atlas, vertical, graph, walk = stacked_model()
    flight = vertical["flights"][0]
    flight["kind"] = "escalator"
    if defect == "wrong_level":
        walk["z"][1] = 0.
    elif defect == "gap":
        separate_pads = unary_union([box(-.3,-.3,.3,.3), box(1.7,-.3,2.3,.3)])
        vertical["surfaces"][0]["geometry"] = mapping(separate_pads)
    elif defect == "missing_geometry":
        flight["terminal_areas"] = []
    pairs, costs, report = escalators(atlas,vertical,graph["surf_id"],graph["cell_area"],
                                      walk["xy"],walk["z"],.6,.5)
    assert report == {status: 1}
    if defect is None:
        assert pairs.tolist() == [[1,0]]
        assert costs[0] == pytest.approx(np.sqrt(13.) / .5)
    else:
        assert not len(pairs)


@pytest.mark.parametrize("defect,status", [(None,"registered_two_way"),
    ("wrong_level","no_supported_landing_pair"), ("remote","no_supported_landing_pair"),
    ("gap","no_supported_step_segment")])
def test_step_uses_named_floors_and_local_source_corridor(defect,status):
    atlas, _, graph, walk = stacked_model()
    atlas["body_nodes"] = [dict(area_index=i) for i in (0,1)]
    transfer = dict(kind="bowl_step", a=0,b=1, a_xy=[0,0], b_xy=[2,0], heights_m=[0.,3.],
                    support_geometry=mapping(box(-.3,-.3,2.3,.3)))
    atlas["transfers"] = [transfer]
    if defect == "wrong_level":
        walk["z"][1] = 0.
        walk["z"][2] = 3.  # An overlapping alternative floor is not the named floor.
    elif defect == "remote":
        transfer["b_xy"] = [8,0]
    elif defect == "gap":
        transfer["support_geometry"] = mapping(unary_union([box(-.3,-.3,.3,.3),box(1.7,-.3,2.3,.3)]))
    pairs,costs,counts = bowl_steps(atlas,graph["surf_id"],graph["off"],walk["xy"],walk["z"],.65)
    assert counts == {status: 1}
    if defect is None:
        assert pairs.tolist() == [[0,1],[1,0]]
        np.testing.assert_allclose(costs,np.sqrt(13.)/.65)
    else:
        assert pairs.shape == (0,2)


def test_named_escalator_transfer_can_supply_missing_terminal_pads():
    atlas, vertical, graph, walk = stacked_model()
    flight = vertical["flights"][0]
    flight.update(kind="escalator", terminal_areas=[])
    atlas["body_nodes"] = [dict(area_index=i) for i in (0,1)]
    atlas["transfers"] = [dict(kind="escalator",reference_id=flight["id"],
                               a=0,b=1,a_xy=[0.,0.],b_xy=[2.,0.],heights_m=[0.,3.],
                               support_geometry=mapping(box(-.3,-.3,2.3,.3)))]
    pairs,_,report = escalators(atlas,vertical,graph["surf_id"],graph["cell_area"],
                                walk["xy"],walk["z"],.6,.5)
    assert pairs.tolist() == [[1,0]]
    assert report == {"registered_downhill": 1}


@pytest.mark.parametrize("wrong_floor, verified",[(False,2),(True,1)])
def test_elevator_stop_evidence_does_not_create_a_ride(wrong_floor,verified):
    atlas,vertical,graph,walk = stacked_model()
    low,high = atlas["areas"][0]["geometry"], atlas["areas"][1]["geometry"]
    atlas["body_nodes"] = [dict(area_index=i) for i in (0,2 if wrong_floor else 1)]
    outline=mapping(box(-.3,-.3,2.3,.3))
    vertical["lift_stacks"]=[dict(id="lift",stops=[
        dict(level_id="lower",elevation_m=0.,geometry=low),dict(level_id="upper",elevation_m=3.,geometry=high)])]
    atlas["transfers"]=[dict(kind="elevator",reference_id="lift",a=0,b=1,a_xy=[.05,0.],b_xy=[1.95,0.],
        landing_level_ids=["lower","upper"],heights_m=[0.,3.],a_centre_geometry=low,b_centre_geometry=high,
        support_geometry=outline,shaft_geometry=outline)]
    # No elevator edges exist in either case.
    audit = VerticalAudit(atlas,vertical,graph,adjacency([(3,4,False)]),walk)
    result = audit.lift_landings(atlas,vertical)
    assert result["verified_source_stops"] == verified
    assert result["stacks_with_at_least_one_verified_two_end_atlas_record"] == int(not wrong_floor)
    assert result["nearby_floor_only_unverified_stops"] == int(wrong_floor)
    assert not result["service_simulated"]
