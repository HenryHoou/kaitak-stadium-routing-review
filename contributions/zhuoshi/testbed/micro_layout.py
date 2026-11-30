"""M1 geometry adapter and directional virtual line counters (local metres)."""
import json

import numpy as np
import shapely
from shapely.geometry import shape
from shapely.ops import nearest_points


class MicroLayout:
    def __init__(self, venue):
        self.venue = venue
        files = venue.manifest["files"]

        def read(key):
            return json.loads((venue.out_dir / files[key]).read_text(encoding="utf-8"))

        self.spawns = read("testbed_spawn" if "testbed_spawn" in files else "spawn")["zones"]
        for z, zone in venue.zones.items():
            if len(self.spawns.get(z, ())) != zone["capacity"]:
                raise ValueError(f"M1 capacity and spawn count disagree for {z}")
        features = read("walkable")["features"]
        self.walk, = [shapely.set_precision(shape(f["geometry"]), 0.001) for f in features
                      if f["properties"]["kind"] == "walkable"]
        self.exits = {f["properties"]["gate_zone"]: shape(f["geometry"]).buffer(-0.01, join_style="mitre")
                      for f in features if f["properties"]["kind"] == "exit"}
        zones = {f["properties"]["zone"]: shape(f["geometry"])
                 for f in features if f["properties"]["kind"] == "zone"}
        if set(zones) != set(venue.zone_ids) or set(self.exits) != set(venue.gates):
            raise ValueError("Walkable features disagree with M1 zone or gate IDs")
        if self.walk.geom_type != "Polygon" or not self.walk.is_valid:
            raise ValueError("M1 must supply one valid connected walkable polygon")
        for z, seats in self.spawns.items():
            if z not in zones or (seats and not np.all(shapely.covers(zones[z].buffer(0.001), shapely.points(seats)))):
                raise ValueError(f"Spawn positions do not match M1 zone {z}")
        if any(g.is_empty or not self.walk.covers(g) for g in self.exits.values()):
            raise ValueError("Exit geometry must lie inside the walkable polygon")
        self.zone_tree = shapely.STRtree([zones[z] for z in venue.zone_ids])
        self.spawn_space = self.walk.buffer(-0.205)
        self.zone_shapes = zones
        line_key = "testbed_lines" if "testbed_lines" in files else "lines"
        lines = {f["id"]: shapely.force_2d(shape(f["geometry"])) for f in read(line_key)["features"]}
        self.midpoints = (venue.line_mid if line_key == "lines" else
                          {lid: line.interpolate(0.5, normalized=True).coords[0] for lid, line in lines.items()})
        self.line_ids = list(venue.counting_lines)
        segments = [lines[lid] for lid in self.line_ids]
        self.line_tree = shapely.STRtree(segments)
        coords = np.array([list(line.coords) for line in segments])
        self.starts = coords[:, 0]
        self.vectors = coords[:, 1] - self.starts
        # M1 line vertices do not encode forward direction. Orient using the destination zone.
        destinations = np.array([zones[venue.lines[lid]["to"]].representative_point().coords[0]
                                 for lid in self.line_ids])
        self.forward_sign = np.sign(cross(self.vectors, destinations - self.starts))
        origins = np.array([zones[venue.lines[lid]["from"]].representative_point().coords[0]
                            for lid in self.line_ids])
        if np.any(cross(self.vectors, origins - self.starts) * self.forward_sign >= 0):
            raise ValueError("Cannot infer forward direction for an M1 counting line")
        self.crossings = np.zeros((len(segments), 2), dtype=int)
        self.contacts = {}

    def spawn_point(self, z, xy):
        point = shapely.Point(xy)
        if self.spawn_space.covers(point):
            return tuple(xy)
        space = self.spawn_space.intersection(self.zone_shapes[z])
        if space.is_empty or not self.zone_shapes[z].buffer(0.001).covers(point):
            raise ValueError(f"Invalid M1 spawn in {z}: {xy}")
        return nearest_points(space, point)[0].coords[0]

    def locate(self, xy):
        points = shapely.points(xy)
        result = np.full(len(points), -1)
        indices, zones = self.zone_tree.query(points, predicate="intersects")
        result[indices] = zones
        missing = result < 0
        if missing.any():  # Sub-metre seams between the exported M1 polygons.
            idx, distances = self.zone_tree.query_nearest(points[missing], return_distance=True, all_matches=False)
            if np.any(distances > 0.3):
                raise ValueError("Agent position outside M1 zones by more than 0.3 m")
            result[np.flatnonzero(missing)[idx[0]]] = idx[1]
        return result

    def observe(self, before, after, agent_ids=None):
        """Return (agent row, line index, forward) for each traversed finite segment."""
        paths = shapely.linestrings(np.stack((before, after), axis=1))
        rows, lines = self.line_tree.query(paths, predicate="intersects")
        vectors = self.vectors[lines]
        old = cross(vectors, before[rows] - self.starts[lines]) * self.forward_sign[lines]
        new = cross(vectors, after[rows] - self.starts[lines]) * self.forward_sign[lines]
        # Resolve a point exactly on a line when it leaves. Touching and reversing
        # must not produce a forward/backward pair for a pedestrian who never crossed.
        old_side, new_side = np.sign(old), np.sign(new)
        for k in np.flatnonzero((old_side == 0) | (new_side == 0)):
            agent = rows[k] if agent_ids is None else agent_ids[rows[k]]
            key = agent, lines[k]
            if new_side[k] == 0:
                if old_side[k]:
                    self.contacts[key] = old_side[k]
            else:
                old_side[k] = self.contacts.pop(key, 0)
        change = old_side * new_side < 0
        rows, lines, forward = rows[change], lines[change], new[change] > 0
        np.add.at(self.crossings, (lines, (~forward).astype(int)), 1)
        return zip(rows.tolist(), lines.tolist(), forward.tolist())

    def line_batch(self):
        result = [{"line_id": lid, "forward": int(f), "backward": int(b)}
                  for lid, (f, b) in zip(self.line_ids, self.crossings)]
        self.crossings.fill(0)
        return result


def cross(a, b):
    return a[:, 0] * b[:, 1] - a[:, 1] * b[:, 0]

