"""Register the course model's stadium exterior in replay XY metres."""
from dataclasses import dataclass
import hashlib
import json

import numpy as np
import shapely
from shapely.affinity import scale
from shapely.geometry import MultiPolygon, Polygon

from .ground_geometry import footprint
from .paths import MODEL


STADIUM_NAME = "Kai Tak Sports Park Kai Tak Stadium"
PARK_NAME = "Kai Tak Sports Park"


@dataclass(frozen=True)
class PlanBoundary:
    footprint: Polygon | MultiPolygon
    registration: dict

    def inside(self, x, y):
        """Include the facade line itself. Unknown positions cannot prove an exit."""
        if not np.all(np.isfinite(x)) or not np.all(np.isfinite(y)):
            raise ValueError("Boundary classification requires finite XY coordinates.")
        return shapely.intersects_xy(self.footprint, x, y)


def _stadium_feature(native):
    ids = [ident for ident, building in native["buildings"].items()
           if building.get("name:en") == STADIUM_NAME]
    if len(ids) != 1:
        raise ValueError("Expected a unique named stadium building in the course model.")
    features = [f for f in native["features"] if f["source_layer"] == "mapxus_building"
                and f["source_properties"].get("id") == ids[0]]
    if len(features) != 1 or not features[0].get("faces"):
        raise ValueError("Expected one triangulated footprint for the named stadium.")
    return features[0]


def _read_native(native_path):
    with open(native_path, "rb") as stream:
        raw = stream.read()
    native = json.loads(raw)
    units = float(native["model_units_per_metre"])
    if not np.isfinite(units) or units <= 0:
        raise ValueError("The mapped footprint requires a positive coordinate scale.")
    return native, units, hashlib.sha256(raw).hexdigest()


def _stadium_outline(feature):
    mesh = footprint(feature)
    if mesh.geom_type != "Polygon" or mesh.is_empty or not mesh.is_valid:
        raise ValueError("Stadium mesh lacks a single valid exterior.")
    # The milestone is beyond the outer facade. Internal open areas remain inside.
    return Polygon(mesh.exterior), len(mesh.interiors)


def _register(outline, feature, digest, units, details):
    metres = scale(outline, xfact=1/units, yfact=1/units, origin=(0, 0))
    shapely.prepare(metres)
    return PlanBoundary(metres, {
        "source": "data/source/Native-model.json",
        "source_sha256": digest,
        "source_layer": feature["source_layer"],
        "feature_id": feature["id"],
        "triangles": len(feature["faces"]),
        "outer_footprint_area_m2": metres.area,
        "model_units_per_metre": units,
        **details,
    })


def load_stadium_boundary(native_path=MODEL.parent / "source" / "Native-model.json"):
    """Use the named building mesh from the full model, in its supplied registration."""
    native, units, digest = _read_native(native_path)
    feature = _stadium_feature(native)
    outline, holes = _stadium_outline(feature)
    return _register(outline, feature, digest, units, {
        "building_name": STADIUM_NAME,
        "building_id": feature["source_properties"]["id"],
        "interior_rings_filled": holes,
        "interpretation": "Plan projection of the course building exterior across all elevations. "
                          "The facade line counts as inside. This model proxy lacks surveyed exit thresholds.",
    })


def load_precinct_boundary(native_path=MODEL.parent / "source" / "Native-model.json", *, include_detached=False):
    """Select the connected mapped park component that covers the complete stadium."""
    native, units, digest = _read_native(native_path)
    stadium = _stadium_feature(native)
    venue_id = stadium["source_properties"].get("ref:venue")
    candidates = [f for f in native["features"] if f["source_layer"] == "mapxus_venue"
                  and venue_id and f["source_properties"].get("id") == venue_id
                  and f["source_properties"].get("name:en") == PARK_NAME]
    if len(candidates) != 1 or not candidates[0].get("faces"):
        raise ValueError("Expected one triangulated sports park feature registered to the stadium.")
    park = candidates[0]
    mesh = footprint(park)
    if mesh.geom_type not in ("Polygon", "MultiPolygon") or mesh.is_empty or not mesh.is_valid:
        raise ValueError("Sports park source lacks a valid polygonal footprint.")
    parts = list(shapely.get_parts(mesh))
    building_outline, _ = _stadium_outline(stadium)
    containing = [component for component in parts if component.covers(building_outline)]
    if len(containing) != 1:
        raise ValueError("Expected one mapped park component containing the complete stadium.")
    outline = mesh if include_detached else containing[0]
    return _register(outline, park, digest, units, {
        "venue_name": PARK_NAME, "venue_id": venue_id, "source_components": len(parts),
        "source_total_area_m2": mesh.area / units**2,
        "selected_components": len(parts) if include_detached else 1,
        "include_detached": include_detached,
        "interpretation": ("All mapped venue components including detached sites." if include_detached
                           else "Only the connected mapped park component covering the entire stadium.") +
                          " The perimeter counts as inside. The event operator's counting perimeter "
                          "has not been registered to this course map.",
    })
