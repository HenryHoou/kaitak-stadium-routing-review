"""Aggregate checks of vertical facility landings against the compiled walking graph."""
import json
from hashlib import sha256
from collections import Counter, defaultdict

import numpy as np
import shapely
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components
from scipy.spatial import cKDTree
from shapely.geometry import Point, shape

from .floor_seams import HEIGHT_M, SNAP_M
from .paths import CACHE, MODEL
from .vertical_links import bowl_steps, escalators
from .final_build import ESC, RES, STAIR


class VerticalAudit:
    def __init__(self, atlas, vertical, graph, registered, walk, bowl=None):
        self.units = float(atlas["model_units_per_metre"])
        self.names = graph["surf_id"].tolist()
        self.by_name = {key: i for i, key in enumerate(self.names)}
        self.owner = graph["cell_area"]
        self.off = graph["off"]
        size = int(walk["base_count"])
        self.xy, self.z = walk["xy"][:size], walk["z"][:size]
        flat = np.array([name.startswith("flat:") for name in self.names])
        self.is_flat = flat[self.owner]
        self.geometry = {i: shape(atlas["areas"][int(self.names[i][5:])]["geometry"])
                         for i in np.flatnonzero(flat)}
        for entry in [*vertical["surfaces"], *(bowl or {}).get("surfaces", [])]:
            if entry["id"] in self.by_name and entry.get("geometry"):
                self.geometry[self.by_name[entry["id"]]] = shape(entry["geometry"])
        for polygon in self.geometry.values():
            shapely.prepare(polygon)
        idx, ptr, portal = (registered[key] for key in ("idx", "ptr", "portal"))
        ordinary = csr_matrix((~portal, idx.copy(), ptr.copy()), shape=(size, size))
        ordinary.eliminate_zeros()
        # An undirected reachability test alone would certify a one-way stair.
        self.two_way = ordinary.minimum(ordinary.T).tocsr()
        self.portals = csr_matrix((portal.copy(), idx.copy(), ptr.copy()), shape=(size, size))
        self.portals.eliminate_zeros()
        self.portal_nodes = np.flatnonzero(np.diff(self.portals.indptr))
        self.portal_tree = cKDTree(self.xy[self.portal_nodes])

    def on_source_surface(self, nodes):
        valid = np.zeros(len(nodes), dtype=bool)
        for owner in np.unique(self.owner[nodes]):
            polygon = self.geometry.get(owner)
            if polygon is None:
                continue
            rows = np.flatnonzero(self.owner[nodes] == owner)
            valid[rows] = shapely.intersects_xy(polygon, *(self.xy[nodes[rows]].astype("f8") * self.units).T)
        return valid

    def at_landing(self, nodes, geometry, height, tolerance):
        xy = self.xy[nodes].astype("f8") * self.units
        return (np.abs(self.z[nodes] - height) <= tolerance) & shapely.intersects_xy(geometry, *xy.T)

    def walking_connection(self, flight, ends, expected_floors=None):
        pieces = [self.by_name[sid] for sid in flight["surface_ids"] if sid in self.by_name]
        if not pieces:
            return "no_compiled_flight_surface"
        nodes = np.concatenate([np.arange(self.off[k], self.off[k+1]) for k in pieces])
        if not len(nodes):
            return "no_compiled_flight_surface"
        outgoing = self.two_way[nodes].tocoo()
        floor_mask = self.is_flat[outgoing.col]
        rows, floor = outgoing.row[floor_mask], outgoing.col[floor_mask]
        if not len(floor):
            return "no_reciprocal_floor_contact_edges"
        incline = nodes[rows]
        supported = ((np.abs(self.z[incline]-self.z[floor]) <= HEIGHT_M)
                     & (np.linalg.norm(self.xy[incline]-self.xy[floor], axis=1) <= SNAP_M + 1e-5)
                     & self.on_source_surface(incline) & self.on_source_surface(floor))
        rows, incline, floor = rows[supported], incline[supported], floor[supported]
        # Each landing needs a registered floor-to-flight edge. A nearby floor
        # on a different level, or a contact at only one end, cannot certify it.
        contacts = []
        for index,(geometry, height) in enumerate(ends):
            valid = self.at_landing(incline, geometry, height, HEIGHT_M)
            if expected_floors is not None:
                valid &= self.owner[floor] == expected_floors[index]
            contacts.append(np.unique(rows[valid]))
        count = sum(bool(len(witnesses)) for witnesses in contacts)
        if count < 2:
            return ("no_verified_landing", "one_verified_landing")[count]
        internal = self.two_way[nodes][:, nodes]
        _, component = connected_components(internal, directed=False)
        if np.intersect1d(component[contacts[0]], component[contacts[1]]).size:
            return "verified_two_way_path"
        return "two_landings_no_verified_through_path"

    def descending_connection(self, ends):
        if abs(ends[0][1]-ends[1][1]) <= HEIGHT_M:
            return "insufficient_height_difference"
        high, low = sorted(ends, key=lambda end: end[1], reverse=True)
        directions = []
        for entry, exit_ in ((high, low), (low, high)):
            bounds = np.asarray(entry[0].bounds).reshape(2, 2) / self.units
            ids = self.portal_nodes[self.portal_tree.query_ball_point(
                bounds.mean(axis=0), np.linalg.norm(bounds[1]-bounds[0])/2 + 1e-6)]
            ids = ids[self.is_flat[ids] & self.at_landing(ids, *entry, HEIGHT_M)]
            ids = ids[self.on_source_surface(ids)]
            destinations = self.portals[ids].indices
            matched = destinations[self.is_flat[destinations] & self.at_landing(destinations, *exit_, HEIGHT_M)]
            directions.append(bool(np.any(self.on_source_surface(matched))))
        if directions == [True, False]:
            return "verified_downhill_portal"
        if directions[1]:
            # A compiled portal has no facility ID. An overlapping independent
            # transfer could supply the reverse edge, so attribution is unknown.
            return "uphill_portal_also_observed" if directions[0] else "uphill_only_observed"
        return "no_verified_downhill_portal"

    def classify(self, flight):
        terminals = flight.get("terminal_areas", [])
        if (len(terminals) != 2 or
            any(not t.get("geometry") or t.get("reference_elevation_m") is None for t in terminals)):
            return "insufficient_terminal_geometry_or_height"
        ends = []
        for terminal in terminals:
            polygon = shape(terminal["geometry"])
            height = float(terminal["reference_elevation_m"])
            if polygon.is_empty or not polygon.is_valid or not np.isfinite(height):
                return "insufficient_terminal_geometry_or_height"
            # Match the 0.65 m landing neighbourhood used by the calibrated
            # builder, retaining the declared terminal datum for this check.
            ends.append((polygon.buffer(.65*self.units), height))
        if flight["kind"] == "escalator":
            return self.descending_connection(ends)
        return self.walking_connection(flight, ends)

    def bowl_transfers(self, atlas):
        """Check each named transfer against its two declared body surfaces."""
        totals = defaultdict(Counter)
        trees = {}
        for t in atlas["transfers"]:
            if t["kind"] not in ("bowl_step", "bowl_incline"):
                continue
            owners = [self.by_name["flat:"+str(atlas["body_nodes"][t[side]]["area_index"])] for side in ("a","b")]
            centers = [np.asarray(t[side+"_xy"]) / self.units for side in ("a","b")]
            if t["kind"] == "bowl_incline":
                ends = [(Point(center*self.units).buffer(1.5*self.units),height)
                        for center,height in zip(centers,t["heights_m"])]
                state = self.walking_connection({"surface_ids": t["source_surface_ids"]}, ends, owners)
            else:
                landings = []
                for k,center,height in zip(owners, centers, t["heights_m"]):
                    if k not in trees:
                        trees[k] = cKDTree(self.xy[self.off[k]:self.off[k+1]])
                    nodes = self.off[k] + np.asarray(trees[k].query_ball_point(center,1.5), dtype=int)
                    landings.append(nodes[(np.abs(self.z[nodes]-height) <= HEIGHT_M) & self.on_source_surface(nodes)])
                if not all(len(nodes) for nodes in landings):
                    state = "no_supported_landing_pair"
                else:
                    support = shape(t["support_geometry"])
                    if not support.is_valid or support.is_empty:
                        state = "insufficient_source_geometry"
                    else:
                        corridor = support.buffer(.015*self.units)
                        directions = []
                        for start,end in (landings, landings[::-1]):
                            found = False
                            for graph in (self.two_way, self.portals):
                                row = graph[start].tocoo()
                                hit = np.isin(row.col, end)
                                if not np.any(hit): continue
                                coords = np.stack((self.xy[start[row.row[hit]]],self.xy[row.col[hit]]),axis=1)
                                if np.any(shapely.covers(corridor, shapely.linestrings(coords*self.units))):
                                    found = True
                                    break
                            directions.append(found)
                        state = ("no_verified_direct_edge","only_one_direction","verified_two_way_direct_edge")[sum(directions)]
            totals[t["kind"]][state] += 1
        return dict(totals)

    def lift_landings(self, atlas, vertical):
        stacks = {lift["id"]: lift["stops"] for lift in vertical["lift_stacks"]}
        stops = {(key,s["level_id"]): s for key,values in stacks.items() for s in values}
        verified, referenced, paired = set(), set(), set()
        floor_trees = {}
        sides, records = Counter(), Counter()
        for t in atlas["transfers"]:
            if t["kind"] != "elevator": continue
            ok = []
            for index,side in enumerate(("a","b")):
                key = t["reference_id"],t["landing_level_ids"][index]
                stored = stops.get(key)
                if stored is None:
                    sides["no_matching_source_stop"] += 1
                    continue
                referenced.add(key)
                height = t["heights_m"][index]
                if abs(height-stored["elevation_m"]) > HEIGHT_M:
                    sides["source_and_atlas_height_disagree"] += 1
                    continue
                pad = shape(t[side+"_centre_geometry"])
                support = shape(t["support_geometry"])
                shaft = shape(t["shaft_geometry"])
                source = shape(stored["geometry"])
                if (any(g.is_empty or not g.is_valid for g in (pad,support,shaft,source))
                    or source.distance(shaft) > .015*self.units):
                    sides["unverified_source_geometry"] += 1
                    continue
                owner = self.by_name["flat:"+str(atlas["body_nodes"][t[side]]["area_index"])]
                if owner not in floor_trees:
                    floor_trees[owner] = cKDTree(self.xy[self.off[owner]:self.off[owner+1]])
                contact = np.asarray(t[side+"_xy"])
                nodes = self.off[owner]+np.asarray(floor_trees[owner].query_ball_point(contact/self.units,1.5),dtype=int)
                nodes = nodes[self.on_source_surface(nodes) & self.at_landing(nodes,pad.buffer(.015*self.units),height,HEIGHT_M)]
                pts = self.xy[nodes].astype("f8")*self.units
                lines = shapely.linestrings(np.stack((pts,np.broadcast_to(contact,pts.shape)),axis=1))
                if np.any(shapely.covers(support.buffer(.015*self.units),lines)):
                    ok.append(key)
                    verified.add(key)
                    sides["verified_named_floor_approach"] += 1
                else:
                    sides["no_supported_named_floor_approach"] += 1
            records[("neither_end","one_end","both_ends")[len(ok)]] += 1
            if len(ok)==2 and ok[0][1]!=ok[1][1]:
                paired.add(t["reference_id"])

        # Shaft outline and level alone cannot identify a landing door. Keep
        # same-height nearby floor cells separate from verified atlas approaches.
        flat_nodes = np.flatnonzero(self.is_flat)
        all_floors = cKDTree(self.xy[flat_nodes])
        nearby = set()
        for key,s in stops.items():
            if key in verified: continue
            footprint = shape(s["geometry"])
            if footprint.is_empty or not footprint.is_valid: continue
            region = footprint.buffer(1.5*self.units)
            bounds = np.array(region.bounds).reshape(2,2)/self.units
            ids = flat_nodes[all_floors.query_ball_point(bounds.mean(axis=0),np.linalg.norm(bounds[1]-bounds[0])/2+1e-6)]
            ids = ids[self.at_landing(ids,region,s["elevation_m"],HEIGHT_M)]
            if np.any(self.on_source_surface(ids)): nearby.add(key)
        levels_per_stack = Counter(key for key,level in verified)
        return dict(
            source_stacks=len(stacks), source_stop_records=sum(len(values) for values in stacks.values()),
            source_stacks_with_at_least_two_distinct_levels=sum(len({s["level_id"] for s in values})>=2
                                                                for values in stacks.values()),
            atlas_referenced_source_stops=len(referenced), verified_source_stops=len(verified),
            nearby_floor_only_unverified_stops=len(nearby), other_unverified_stops=len(stops)-len(verified)-len(nearby),
            stacks_with_at_least_two_verified_distinct_levels=sum(n>=2 for n in levels_per_stack.values()),
            stacks_with_at_least_one_verified_two_end_atlas_record=len(paired),
            atlas_approach_sides=dict(sides), atlas_transfer_records_by_verified_ends=dict(records),
            service_simulated=False,
        )


def audit(atlas, vertical, graph, registered, walk, bowl=None):
    checker = VerticalAudit(atlas, vertical, graph, registered, walk, bowl)
    flights = defaultdict(Counter)
    for flight in vertical["flights"]:
        flights[flight["kind"]][checker.classify(flight)] += 1
    lift_ids = {f["id"] for f in vertical["lift_stacks"]}
    lift_transfers = [t["reference_id"] for t in atlas["transfers"] if t["kind"] == "elevator"]
    pairs, _, sources = escalators(atlas, vertical, checker.names, checker.owner, checker.xy, checker.z, RES, ESC)
    expected = len(pairs)
    forward = reverse = 0
    if expected:
        forward = int(np.count_nonzero(np.asarray(checker.portals[pairs[:,0], pairs[:,1]])))
        reverse = int(np.count_nonzero(np.asarray(checker.portals[pairs[:,1], pairs[:,0]])))
    steps, _, step_sources = bowl_steps(atlas, checker.names, checker.off, checker.xy, checker.z, STAIR)
    step_edges = 0
    if len(steps):
        start, end = steps.T
        step_edges = int(np.count_nonzero(np.asarray(checker.portals[start,end]) |
                                          np.asarray(checker.two_way[start,end])))
    return {
        "flight_records": len(vertical["flights"]), "source_terminal_area_checks": dict(flights),
        "atlas_bowl_transfers": checker.bowl_transfers(atlas) if bowl is not None else None,
        "named_step_registration": dict(source_transfer_status=step_sources, supported_directed_pairs=len(steps),
                                        supported_pairs_present=step_edges),
        "escalator_registration": dict(source_flight_status=sources, supported_portal_pairs=expected,
                                       supported_pairs_present_downhill=forward,
                                       supported_pairs_with_coincident_reverse_portal=reverse),
        "landing_xy_margin_m": .65, "landing_height_tolerance_m": HEIGHT_M,
        "floor_flight_contact_max_m": SNAP_M,
        "scenario_excludes_elevators": {
            "source_stacks": len(lift_ids), "atlas_transfer_records": len(lift_transfers),
            "source_stacks_referenced_by_atlas": len(lift_ids.intersection(lift_transfers))},
        "elevator_landing_evidence": checker.lift_landings(atlas,vertical),
        "unresolved_source_facility_records": dict(Counter(r["kind"] for r in vertical["unresolved"])),
        "atlas_failed_transfer_records": dict(Counter(r["kind"] for r in atlas["failed_transfers"])),
        "basis": [
            "Stairs, steps and ramps need reciprocal ordinary edges at both landings and a reciprocal path inside the flight.",
            "Contact endpoints must lie on their respective source floor and flight footprints.",
            "Escalators require a portal joining height- and footprint-supported floor cells in the downhill direction.",
            "Registration can also use an atlas transfer on its two named floors, with a source-supported ride. The separate terminal-area check uses only the flight pads.",
            "Portal IDs are absent in the compiled graph. A matching edge establishes compatibility, not facility provenance.",
            "Fixed reference elevations are used even for graded terminals. Unverified landings can require better height evidence.",
            "Source inventory, atlas failures and flight results count different records and must not be added.",
            "Named bowl steps are checked for direct edges near the two declared landing coordinates; an indirect route may exist.",
        ],
    }


def main():
    atlas = json.loads((MODEL / "Arrival-event-north_end-area-atlas.json").read_bytes())
    vertical = json.loads((MODEL / "Vertical-assembly.json").read_bytes())
    bowl = json.loads((MODEL / "Bowl-access.json").read_bytes())
    with (np.load(CACHE / "graph.npz") as graph, np.load(CACHE / "registered-edges.npz") as registered,
          np.load(CACHE / "walk.npz") as walk):
        result = audit(atlas, vertical, graph, registered, walk, bowl)
    registration_log = json.loads((CACHE / "walking-seams.json").read_bytes())
    result["rejected_incline_contacts_after_height_calibration"] = registration_log.get(
        "rejected_incline_contacts_after_height_calibration")
    result["compiled_inputs_sha256"] = {}
    for name in ("graph.npz","registered-edges.npz","walk.npz"):
        digest = sha256()
        with (CACHE / name).open("rb") as source:
            for chunk in iter(lambda: source.read(1024 * 1024), b""):
                digest.update(chunk)
        result["compiled_inputs_sha256"][name] = digest.hexdigest()
    print(json.dumps(result, indent=2, allow_nan=False))


if __name__ == "__main__":
    main()
