import json

import numpy as np
import pytest

from sim_review.stadium_boundary import PARK_NAME, STADIUM_NAME, load_precinct_boundary, load_stadium_boundary


def write_source(tmp_path, *, scale=2, copies=1):
    # The replay is in metres. The source is in model units, offset from zero.
    feature = {"source_layer": "mapxus_building", "id": "course-feature",
               "source_properties": {"id": "stadium", "ref:venue": "park"},
               "vertices": [[2, 2], [6, 2], [6, 6], [2, 6]], "faces": [[0, 1, 2], [0, 2, 3]]}
    # The detached facility is larger than the park component around the building.
    site = {"id": "park-feature", "source_layer": "mapxus_venue",
            "source_properties": {"id": "park", "name:en": PARK_NAME},
            "vertices": [[0, 0], [8, 0], [8, 8], [0, 8], [10, 0], [20, 0], [20, 10], [10, 10]],
            "faces": [[0, 1, 2], [0, 2, 3], [4, 5, 6], [4, 6, 7]]}
    path = tmp_path / "Native-model.json"
    path.write_text(json.dumps({"model_units_per_metre": scale, "buildings": {"stadium": {"name:en": STADIUM_NAME}},
                                "features": [site] + [feature] * copies}))
    return path


def test_building_outer_face_is_in_replay_metres_and_touching_counts_inside(tmp_path):
    boundary = load_stadium_boundary(write_source(tmp_path))
    assert boundary.registration["outer_footprint_area_m2"] == pytest.approx(4)
    assert boundary.inside([0, 1, 2, 3, 4], [2] * 5).tolist() == [False, True, True, True, False]
    with pytest.raises(ValueError, match="finite XY"):
        boundary.inside(np.nan, 2)


@pytest.mark.parametrize("copies", [0, 2])
def test_shared_site_outline_cannot_replace_missing_or_ambiguous_building(tmp_path, copies):
    with pytest.raises(ValueError, match="one triangulated footprint"):
        load_stadium_boundary(write_source(tmp_path, copies=copies))


def test_footprint_scale_must_be_positive(tmp_path):
    with pytest.raises(ValueError, match="positive coordinate scale"):
        load_stadium_boundary(write_source(tmp_path, scale=0))


def test_park_uses_stadium_containment_and_can_include_detached_sites(tmp_path):
    path = write_source(tmp_path)
    main = load_precinct_boundary(path)
    all_parts = load_precinct_boundary(path, include_detached=True)
    assert main.registration["source_components"] == all_parts.registration["selected_components"] == 2
    assert main.registration["outer_footprint_area_m2"] == pytest.approx(16)
    assert main.inside([2, 4, 4.5, 6], [1]*4).tolist() == [True, True, False, False]
    assert all_parts.inside(6, 1)


def test_park_cannot_be_guessed_from_a_mesh_with_no_building_containment(tmp_path):
    path = write_source(tmp_path)
    native = json.loads(path.read_bytes())
    native["features"][0]["faces"] = [[4, 5, 6], [4, 6, 7]]
    path.write_text(json.dumps(native))
    with pytest.raises(ValueError, match="containing the complete stadium"):
        load_precinct_boundary(path)
