"""Register downhill escalator portals only where source geometry supports both ends."""
from collections import Counter, defaultdict

import numpy as np
import shapely
from scipy.spatial import cKDTree
from shapely.geometry import Point, shape

from .floor_seams import HEIGHT_M


def bowl_steps(atlas, names, off, xy, z, walking_speed):
    """Compile reciprocal pairs of named landing cells across source step footprints."""
    units = float(atlas["model_units_per_metre"])
    by_name = {name: i for i,name in enumerate(names)}
    floors, trees = {}, {}
    counts, links = Counter(), {}
    for transfer in atlas["transfers"]:
        if transfer["kind"] != "bowl_step": continue
        support = shape(transfer["support_geometry"])
        heights = transfer.get("heights_m", [])
        if (support.is_empty or not support.is_valid or len(heights) != 2
                or any(h is None or not np.isfinite(h) for h in heights)):
            counts["insufficient_source_geometry_or_height"] += 1
            continue
        landings = []
        for side,height in zip(("a","b"), heights):
            area = atlas["body_nodes"][transfer[side]]["area_index"]
            k = by_name["flat:" + str(area)]
            if k not in trees:
                trees[k] = cKDTree(xy[off[k]:off[k+1]])
                floors[k] = shape(atlas["areas"][area]["geometry"])
                shapely.prepare(floors[k])
            center = np.asarray(transfer[side+"_xy"]) / units
            nodes = off[k] + np.asarray(trees[k].query_ball_point(center,1.5), dtype=int)
            selected = ((np.abs(z[nodes]-height) <= HEIGHT_M)
                        & shapely.intersects_xy(floors[k], *(xy[nodes].astype("f8")*units).T))
            nodes = nodes[selected]
            landings.append(nodes[np.lexsort((nodes, np.linalg.norm(xy[nodes]-center,axis=1)))])
        if not all(len(nodes) for nodes in landings):
            counts["no_supported_landing_pair"] += 1
            continue
        a,b = np.meshgrid(*landings,indexing="ij")
        a,b = a.ravel(),b.ravel()
        lines = shapely.linestrings(np.stack((xy[a],xy[b]),axis=1).astype("f8")*units)
        planar_run = np.linalg.norm(xy[a]-xy[b], axis=1)
        inside = shapely.covers(support.buffer(.015*units), lines) & (a!=b) & (planar_run>1e-6)
        if not np.any(inside):
            counts["no_supported_step_segment"] += 1
            continue
        # Keep the existing maximum of six lanes, only over checked segments.
        used_a, used_b = set(), set()
        for i,j in zip(a[inside],b[inside]):
            if i in used_a or j in used_b: continue
            seconds = max(.4, np.hypot(np.linalg.norm(xy[i]-xy[j]), z[i]-z[j]) / walking_speed)
            links[int(i),int(j)] = links[int(j),int(i)] = seconds
            used_a.add(i); used_b.add(j)
            if len(used_a)==6: break
        counts["registered_two_way"] += 1
    pairs = np.array(sorted(links),dtype="i4").reshape(-1,2)
    return pairs,np.array([links[tuple(pair)] for pair in pairs],dtype="f4"),dict(counts)


def escalators(atlas, vertical, names, owners, xy, z, resolution, ride_speed):
    units = float(atlas["model_units_per_metre"])
    floor = {i: shape(atlas["areas"][int(name[5:])]["geometry"])
             for i, name in enumerate(names) if name.startswith("flat:")}
    by_name = {name: i for i, name in enumerate(names)}
    ids = np.flatnonzero(np.isin(owners, list(floor)))
    tree = cKDTree(xy[ids])
    transfers = defaultdict(list)
    for transfer in atlas["transfers"]:
        if transfer["kind"] == "escalator":
            transfers[transfer["reference_id"]].append(transfer)
    surfaces = {s["id"]: s for s in vertical["surfaces"]}
    counts = Counter()
    links = {}

    def landing_nodes(region, center, height, allowed):
        bounds = np.array(region.bounds).reshape(2, 2) / units
        near = tree.query_ball_point(bounds.mean(axis=0), np.linalg.norm(bounds[1]-bounds[0])/2 + 1e-6)
        nodes = ids[near]
        if allowed:
            nodes = nodes[np.isin(owners[nodes], list(allowed))]
        nodes = nodes[np.abs(z[nodes] - height) <= HEIGHT_M]
        nodes = nodes[shapely.intersects_xy(region, *(xy[nodes].astype("f8")*units).T)]
        inside = np.zeros(len(nodes), dtype=bool)
        for k in np.unique(owners[nodes]):
            subset = owners[nodes] == k
            if floor[k].is_valid:
                inside[subset] = shapely.intersects_xy(floor[k], *(xy[nodes[subset]].astype("f8")*units).T)
        nodes = nodes[inside]
        distance = np.linalg.norm(xy[nodes] - center, axis=1)
        return nodes[np.lexsort((nodes, distance))]

    for flight in vertical["flights"]:
        if flight["kind"] != "escalator":
            continue
        terminals = flight.get("terminals", [])
        if len(terminals) != 2:
            counts["insufficient_terminal_evidence"] += 1
            continue
        length = np.linalg.norm(np.subtract(terminals[0]["xy"], terminals[1]["xy"])) / units
        width = max(.9, float(flight.get("full_source_area_m2", 0.)) / max(.5, length))
        lanes = max(1, min(12, int(round(width / resolution))))
        options = []
        named_floors = [set(), set()]  # uphill and downhill end respectively
        for t in transfers[flight["id"]]:
            heights = t["heights_m"]
            if abs(heights[0]-heights[1]) <= HEIGHT_M:
                continue
            ends = []
            for side in ("a", "b"):
                k = by_name["flat:" + str(atlas["body_nodes"][t[side]]["area_index"])]
                center = np.asarray(t[side+"_xy"]) / units
                region = Point(center*units).buffer(1.5*units)
                ends.append((region, center, heights[len(ends)], {k}))
            ends.sort(key=lambda end: end[2], reverse=True)
            for i, end in enumerate(ends): named_floors[i].update(end[3])
            support = shape(t["support_geometry"])
            if support.is_valid and not support.is_empty:
                options.append((ends, support))
        source_ends = flight.get("terminal_areas", [])
        if len(source_ends) == 2 and all(t.get("geometry") and t.get("reference_elevation_m") is not None for t in source_ends):
            pads = [shape(t["geometry"]) for t in source_ends]
            pieces = [shape(surfaces[sid]["geometry"]) for sid in flight["surface_ids"]
                      if sid in surfaces and surfaces[sid].get("geometry")]
            if all(p.is_valid and not p.is_empty for p in pads + pieces) and pieces:
                ends = sorted(((p.buffer(.65*units), np.asarray(p.centroid.coords[0])/units,
                                t["reference_elevation_m"]) for p,t in zip(pads, source_ends)),
                              key=lambda end: end[2], reverse=True)
                if ends[0][2]-ends[1][2] > HEIGHT_M:
                    options.append(([(*end, named_floors[i]) for i,end in enumerate(ends)],
                                    shapely.union_all(pads + pieces)))
        chosen = set()
        had_landings = False
        for ends, support in options:
            high, low = [landing_nodes(*end) for end in ends]
            if not len(high) or not len(low):
                continue
            had_landings = True
            # Test the full straight ride used by advance(), including each
            # approach on its own floor within the registered landing window.
            # A nearby floor separated by a gap cannot make a valid segment.
            for ka in np.unique(owners[high]):
                for kb in np.unique(owners[low]):
                    if ka == kb:
                        continue
                    pool = max(lanes * 8, 24)
                    a = high[owners[high] == ka][:pool]
                    b = low[owners[low] == kb][:pool]
                    corridor = shapely.union_all([support, floor[ka].intersection(ends[0][0]),
                                                  floor[kb].intersection(ends[1][0])]).buffer(.015*units)
                    aa, bb = np.meshgrid(a, b, indexing="ij")
                    aa, bb = aa.ravel(), bb.ravel()
                    segments = shapely.linestrings(np.stack((xy[aa], xy[bb]), axis=1).astype("f8")*units)
                    keep = (z[aa] > z[bb]) & shapely.covers(corridor, segments)
                    # Prefer near-centre terminals, spreading lanes over distinct cells.
                    used_a, used_b = set(), set()
                    for i, j in zip(aa[keep], bb[keep]):
                        if i in used_a or j in used_b:
                            continue
                        chosen.add((int(i), int(j))); used_a.add(i); used_b.add(j)
                        if len(used_a) == lanes: break
        if chosen:
            counts["registered_downhill"] += 1
            for a, b in chosen:
                links[a,b] = np.hypot(np.linalg.norm(xy[a]-xy[b]), z[a]-z[b]) / ride_speed
        elif not options: counts["insufficient_terminal_evidence"] += 1
        elif not had_landings: counts["no_supported_landing_pair"] += 1
        else: counts["no_supported_ride_segment"] += 1
    pairs = np.array(sorted(links), dtype="i4").reshape(-1, 2)
    costs = np.array([links[tuple(pair)] for pair in pairs], dtype="f4")
    return pairs, costs, dict(counts)
