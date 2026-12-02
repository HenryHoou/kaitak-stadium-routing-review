"""Transport registrations on overlapping, hypothetical model storeys."""
import numpy as np
import pytest
from shapely.geometry import box, mapping

pytest.importorskip("scipy")
from sim_review import destinations as dest


@pytest.fixture
def registration():
    floor = mapping(box(-3, -3, 3, 3))
    atlas = {"model_units_per_metre": 2., "origins": [], "body_nodes": [],
             "areas": [{"geometry": floor, "profile": {"kind": "constant"}} for _ in range(2)]}
    spec = dict(id="destination", evidence="fixture", confidence="inferred", x_m=0., y_m=0., height_m=3.)
    return dict(atlas=atlas, additions=dict(endpoints=[spec], model_units_per_metre=2.),
                levels={"upper": {"elevation_m": 3.}}, xy=np.array([[0., 0.], [.5, 0.]]),
                z=np.array([0., 3.]), owners=np.array([0, 1]),
                surfaces=np.array(["flat:0", "flat:1"]), names=["destination"], origin_keys={})


def test_point_uses_supported_height_instead_of_closest_xy(registration):
    groups, report = dest.receiving_cells(**registration)
    assert groups[0].tolist() == [1]
    assert report[0]["source_confidence"] == "inferred"
    assert not report[0]["declared_level"]


@pytest.mark.parametrize("case", ("too_far", "ambiguous", "outside_floor", "overlap"))
def test_point_must_have_one_nearby_nonoverlapping_receiver(registration, case):
    if case == "too_far":
        registration["additions"]["endpoints"][0]["x_m"] = 4
    elif case == "ambiguous":
        registration["z"][:] = 3.
    elif case == "outside_floor":
        registration["atlas"]["areas"][1]["geometry"] = mapping(box(2, 2, 4, 4))
    else:
        new = dict(registration["additions"]["endpoints"][0], id="other")
        registration["names"].append("other")
        registration["additions"]["endpoints"].append(new)
    with pytest.raises(ValueError):
        dest.receiving_cells(**registration)


def test_atlas_polygon_honours_named_floor_and_declared_level(registration):
    atlas = registration["atlas"]
    registration["origin_keys"]["destination"] = "origin"
    atlas["body_nodes"].append(dict(area_index=1, elevation_m=3.))
    atlas["origins"].append(dict(id="origin", source_id="source", level_id="upper", body_node=0,
                                 source_point_xy=[0., 0.], spawn_region=mapping(box(-3, -3, 3, 3))))
    registration["z"][0] = 3.
    sinks, rows = dest.receiving_cells(**registration)
    assert sinks[0].tolist() == [1]
    assert rows[0]["declared_level"] and rows[0]["atlas_source_id_present"]
    registration["z"][1] = 2.
    with pytest.raises(ValueError, match="floor elevation"):
        dest.receiving_cells(**registration)


def test_cache_marker_detects_missing_or_stale_graph(tmp_path, monkeypatch):
    hashes = {"graph": "original"}
    monkeypatch.setattr(dest, "registration_hashes", lambda cache: hashes)
    with pytest.raises(ValueError, match="missing or stale"):
        dest.verify_registration(tmp_path)
    dest.save_registration([], tmp_path)
    assert dest.verify_registration(tmp_path)["schema"] == dest.SCHEMA
    hashes["graph"] = "different"
    with pytest.raises(ValueError, match="missing or stale"):
        dest.verify_registration(tmp_path)
