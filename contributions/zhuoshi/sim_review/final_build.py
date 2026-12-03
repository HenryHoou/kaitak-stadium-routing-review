"""Final graph: atlas floors + bowl aisles + width-tagged contacts + flights.

Why the bowl needs the aisles: the atlas only carries the row bands. The gaps
between rows - the surfaces people actually step down through - live in
Bowl-access.json (2,559 aisle treads), and Bowl-area-contacts.json says which
two surfaces touch and how wide that contact is (8,479 entries). Without those
the rows are islands, which is exactly what the last build showed.

Nodes   every surface of three sources: 783 atlas floors, 2,559 bowl aisle
        treads, and nothing else is invented
Edges   within a surface (8-neighbour), between surfaces that physically touch
        (plan distance < 0.9 m and elevation within 0.6 m), the width-tagged
        bowl contacts, and the 270 flights that already represent stairs as
        ramps. Escalators run downhill only; lifts are not used.
"""
from __future__ import annotations

import json
import math
import pathlib
import time
from collections import defaultdict

import numpy as np
from PIL import Image, ImageDraw
from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.spatial import cKDTree
from shapely.geometry import shape
from shapely import polygons, points
from shapely.strtree import STRtree

from .paths import MODEL, OUT, CACHE, DEMAND
from .destinations import ENDPOINTS
from .floor_grid import covered_centers, covered_steps

RES, ERODE, SNAP, DZ = 0.6, 0.18, 0.90, 0.60
WALK, STAIR, RAMP, ESC = 1.25, 0.65, 0.90, 0.65
MAX_LINKS = 400

def build():
    CACHE.mkdir(parents=True, exist_ok=True)
    t0 = time.perf_counter()
    atlas = json.load(open(MODEL / 'Arrival-event-north_end-area-atlas.json', encoding='utf-8'))
    bowl = json.load(open(MODEL / 'Bowl-access.json', encoding='utf-8'))
    contacts = json.load(open(MODEL / 'Bowl-area-contacts.json', encoding='utf-8'))['contacts']
    vert = json.load(open(MODEL / 'Vertical-assembly.json', encoding='utf-8'))
    u = atlas['model_units_per_metre']

    surfs = []          # (id, geom, z, kind, speed)
    by_id = {}
    seen = set()
    for nd in atlas['body_nodes']:
        ai = nd['area_index']
        if ai in seen:
            continue
        seen.add(ai)
        z = nd.get('elevation_m')
        sid = f'flat:{ai}'
        by_id[sid] = len(surfs)
        surfs.append(dict(id=sid, geom=shape(atlas['areas'][ai]['geometry']),
                          z=float(z) if z is not None else 0.0, kind='flat', speed=WALK))
    n_flat = len(surfs)
    for s in bowl.get('surfaces') or []:
        if 'geometry' not in s:
            continue
        z = s.get('elevation_m')
        sid = str(s['id'])
        if sid in by_id:
            continue
        by_id[sid] = len(surfs)
        surfs.append(dict(id=sid, geom=shape(s['geometry']),
                          z=float(z) if z is not None else 0.0,
                          kind='aisle', speed=1.05))
    print(f'  surfaces {len(surfs)} ({n_flat} floors + {len(surfs)-n_flat} bowl aisles) '
          f'({time.perf_counter()-t0:.1f} s)')

    bridge_meshes = {}
    bridge_ids = {'external-ib5000:1310029418', 'external-ib5000:1310038403'}
    external = json.loads((MODEL / 'External-assembly.json').read_bytes())
    for source in external['surfaces']:
        if source['id'] not in bridge_ids:
            continue
        k = len(surfs)
        by_id[source['id']] = k
        vertices = np.asarray(source['vertices'])
        # Convert mesh z to the source absolute datum, using its published minimum.
        h = (vertices[:,2]-vertices[:,2].min())/u + source['height_range_m'][0]
        bridge_meshes[k] = (vertices[:,:2], np.asarray(source['faces']), h)
        surfs.append(dict(id=source['id'], geom=shape(source['geometry']),
                          z=float(np.median(h)), kind='bridge', speed=WALK))

    from .floor_seams import SNAP_M, HEIGHT_M, doors
    ramp_meshes={};ramp_owner={};ramp_contacts=defaultdict(list)
    flights={f['id']:f for f in vert['flights'] if f['kind'] in ('stairs','steps','ramp')}
    for t in atlas['transfers']:
        if t['kind'] not in ('stairs','steps','ramp','bowl_incline'):continue
        for side in ('a','b'):
            level=atlas['body_nodes'][t[side]]['area_index']
            ramp_contacts[t['reference_id']].append((by_id[f'flat:{level}'],np.asarray(t[side+'_xy'])/u))
    owners={s:f['id'] for f in flights.values() for s in f['surface_ids']}
    for t in atlas['transfers']:
        if t['kind']=='bowl_incline':
            owners.update((s,t['reference_id']) for s in t.get('source_surface_ids',[]))
    for s in [*vert['surfaces'],*bowl['surfaces']]:
        fid=owners.get(s['id'])
        if not fid or not s.get('faces') or not s.get('geometry'):continue
        k=by_id.get(s['id'],len(surfs))
        vertices=np.asarray(s['vertices']); faces=np.asarray(s['faces'])
        h=vertices[:,2]/u+atlas['vertical_datum_m']
        surface=dict(id=s['id'],geom=shape(s['geometry']),z=float(np.median(h)),kind='incline',speed=WALK)
        if k==len(surfs):surfs.append(surface);by_id[s['id']]=k
        else:surfs[k]=surface
        ramp_meshes[k]=(vertices[:,:2],faces,h);ramp_owner[k]=fid
    ns = len(surfs)
    off = np.zeros(ns + 1, np.int64)
    nx = np.zeros(ns, np.int32); ny = np.zeros(ns, np.int32)
    x0 = np.zeros(ns, np.float64); y0 = np.zeros(ns, np.float64)
    masks = []
    for k, s in enumerate(surfs):
        g = s['geom']
        if s['kind'] == 'flat' and ERODE > 0:
            # ERODE is in metres; source geometries are in model units.
            e = g.buffer(-ERODE * u, join_style=2)
            if not e.is_empty:
                g = e
        b = g.bounds
        ax0, ay0, ax1, ay1 = b[0] / u, b[1] / u, b[2] / u, b[3] / u
        anx = max(1, int(math.ceil((ax1 - ax0) / RES)) + 1)
        any_ = max(1, int(math.ceil((ay1 - ay0) / RES)) + 1)
        img = Image.new('L', (anx, any_), 0)
        dr = ImageDraw.Draw(img)
        for poly in getattr(g, 'geoms', [g]):
            if poly.geom_type != 'Polygon' or poly.is_empty:
                continue
            dr.polygon([((px / u - ax0) / RES, (py / u - ay0) / RES)
                        for px, py in poly.exterior.coords], fill=1)
            for ring in poly.interiors:
                dr.polygon([((px / u - ax0) / RES, (py / u - ay0) / RES)
                            for px, py in ring.coords], fill=0)
        m = np.asarray(img, dtype=bool)
        if s['kind'] == 'flat':
            m = covered_centers(s['geom'], m, ax0, ay0, RES, u)
        if k in ramp_meshes:
            import shapely
            qx=(ax0+(np.arange(anx)+.5)*RES)*u;qy=(ay0+(np.arange(any_)+.5)*RES)*u
            m=shapely.intersects_xy(g,qx[None,:],qy[:,None])
        if not m.any():
            rp = g.representative_point()
            ax0 = rp.x / u - RES / 2; ay0 = rp.y / u - RES / 2
            anx = any_ = 1
            m = np.ones((1, 1), bool)
        nx[k], ny[k], x0[k], y0[k] = anx, any_, ax0, ay0
        off[k + 1] = off[k] + int(m.sum())
        masks.append(m)
    total = int(off[-1])
    cx = np.zeros(total, np.float32); cy = np.zeros(total, np.float32)
    cs = np.zeros(total, np.int32)
    for k in range(ns):
        ids = np.flatnonzero(masks[k].ravel())
        sl = slice(off[k], off[k] + len(ids))
        cx[sl] = x0[k] + (ids % nx[k] + 0.5) * RES
        cy[sl] = y0[k] + (ids // nx[k] + 0.5) * RES
        cs[sl] = k
    print(f'  {total:,} cells ({time.perf_counter()-t0:.1f} s)')

    # Heights are in metres; registered XY in the source triangle mesh is not.
    source_fields = json.loads((MODEL / 'Site-height-fields-constrained.json').read_bytes())
    deck = next(f for f in source_fields['fields'] if f['title'].endswith('2F'))
    decks = {by_id[f'flat:{ai}'] for ai in seen
             if atlas['areas'][ai]['profile'].get('level_id') == deck['level_id']}
    cell_z = np.array([surface['z'] for surface in surfs], np.float32)[cs]
    deck_ids = np.flatnonzero(np.isin(cs, list(decks)))
    def sample_mesh(ids, xy, faces, h):
        tri = xy[faces]
        basis=tri[:,1:]-tri[:,:1]
        faces=faces[np.abs(np.linalg.det(basis))>1e-12]
        tri=xy[faces]
        query_xy = np.column_stack([cx[ids], cy[ids]]) * u
        samples, triangles = STRtree(polygons(tri)).query(points(query_xy), predicate='intersects')
        basis = tri[triangles, 1:] - tri[triangles, :1]
        weights = np.linalg.solve(basis.transpose(0, 2, 1), (query_xy[samples]-tri[triangles,0])[:,:,None])[:,:,0]
        heights = h[faces[triangles]]
        cell_z[ids[samples]] = heights[:,0] + np.sum(weights*(heights[:,1:]-heights[:,:1]),axis=1)
        outside = np.setdiff1d(np.arange(len(ids)),samples)
        if len(outside):
            near = cKDTree(xy).query(query_xy[outside])[1]
            cell_z[ids[outside]] = h[near]
    sample_mesh(deck_ids, np.asarray(deck['xy']), np.asarray(deck['faces']), np.asarray(deck['heights_m']))
    for k, mesh in (bridge_meshes | ramp_meshes).items():
        sample_mesh(np.arange(off[k],off[k+1]), *mesh)

    src, dst, cst, pt = [], [], [], []

    def add(a, b, c, portal=True):
        a = np.atleast_1d(np.asarray(a, np.int64)); b = np.atleast_1d(np.asarray(b, np.int64))
        src.append(a); dst.append(b)
        cst.append(np.broadcast_to(np.asarray(c, np.float32), (len(a),)))
        pt.append(np.full(len(a), portal, bool))

    for k in range(ns):
        loc = np.full(int(nx[k]) * int(ny[k]), -1, np.int64)
        loc[np.flatnonzero(masks[k].ravel()).astype(np.int64)] = np.arange(off[k], off[k + 1])
        pad = np.full((ny[k] + 2, nx[k] + 2), -1, np.int64)
        pad[1:-1, 1:-1] = loc.reshape(ny[k], nx[k])
        v = max(surfs[k]['speed'], 0.2)
        for dy, dx, st in ((0, 1, 1.0), (1, 0, 1.0), (1, 1, math.sqrt(2)), (1, -1, math.sqrt(2))):
            p = pad[1:1 + ny[k], 1:1 + nx[k]]
            q = pad[1 + dy:1 + dy + ny[k], 1 + dx:1 + dx + nx[k]]
            ok = (p >= 0) & (q >= 0)
            if ok.any():
                pi, qi = p[ok], q[ok]
                c = np.full(len(pi), st * RES / v, np.float32)
                if surfs[k]['kind'] == 'flat':
                    supported = covered_steps(surfs[k]['geom'], cx, cy, pi, qi, u)
                    pi, qi, c = pi[supported], qi[supported], c[supported]
                if k in ramp_meshes:
                    axy=np.column_stack((cx[pi],cy[pi]));bxy=np.column_stack((cx[qi],cy[qi]))
                    ok=shapely.covers(surfs[k]['geom'],shapely.linestrings(np.stack((axy,bxy),axis=1)*u))
                    pi,qi=pi[ok],qi[ok]
                    c=np.hypot(st*RES,cell_z[pi]-cell_z[qi])/WALK
                add(pi, qi, c, False); add(qi, pi, c, False)

    trees = {}
    for k in range(ns):
        trees[k] = cKDTree(np.column_stack([cx[off[k]:off[k + 1]], cy[off[k]:off[k + 1]]]))
    geoms = [s['geom'] for s in surfs]
    zs = np.asarray([s['z'] for s in surfs], np.float32)
    tree = STRtree(geoms)
    walk_xy=np.column_stack((cx,cy));ramp_joins=defaultdict(set)
    def join_incline(i,j):
        k=i if i in ramp_meshes else j;other=j if i==k else i;fid=ramp_owner[k]
        if other in ramp_meshes:
            if ramp_owner[other]!=fid:return
            contact=None
        elif surfs[other]['kind']=='flat':
            contact=[q for body,q in ramp_contacts[fid] if body==other]
            end_areas=[shape(t['geometry']) for t in flights.get(fid,{}).get('terminal_areas',[])]
            if not contact and not end_areas:return
        else:return
        a=np.arange(off[k],off[k+1]);dist,b=trees[other].query(walk_xy[a],k=min(12,int(off[other+1]-off[other])),distance_upper_bound=SNAP_M)
        if dist.ndim==1:dist=dist[:,None];b=b[:,None]
        row,col=np.nonzero(np.isfinite(dist));a=a[row];b=off[other]+b[row,col]
        if not len(a):return
        dz=np.abs(cell_z[a]-cell_z[b])
        if contact is None:
            allowed=dz<=np.maximum(.18,dist[row,col]*.85)
        else:
            in_end=np.zeros(len(a),bool)
            for p in end_areas:in_end|=shapely.intersects_xy(p.buffer(RES*u),cx[a]*u,cy[a]*u)
            if contact:
                # Existing paired terminals identify which floor a flight serves.
                for q in contact:in_end|=np.linalg.norm(walk_xy[a]-q,axis=1)<=SNAP_M
            allowed=in_end&(dz<=HEIGHT_M)
        a,b=a[allowed],b[allowed]
        if not len(a):return
        xmin,ymin,xmax,ymax=geoms[k].bounds
        margin=SNAP_M*u
        window=shapely.box(xmin-margin,ymin-margin,xmax+margin,ymax+margin)
        support=geoms[k].union(geoms[other].intersection(window)).buffer(.015*u)
        lines=shapely.linestrings(np.stack((walk_xy[a],walk_xy[b]),axis=1)*u)
        ok=shapely.covers(support,lines);a,b=a[ok],b[ok]
        if len(a):
            dt=np.maximum(.01,np.hypot(np.linalg.norm(walk_xy[a]-walk_xy[b],axis=1),cell_z[a]-cell_z[b])/WALK)
            add(a,b,dt,False);add(b,a,dt,False)
            if other not in ramp_meshes:ramp_joins[fid].add(other)
    pairs = 0; seam = 0
    for i in range(ns):
        for j in tree.query(geoms[i], predicate='dwithin', distance=SNAP_M * u):
            j = int(j)
            if j<=i:continue
            if surfs[i]['kind'] == surfs[j]['kind'] == 'flat':
                # The registered planar pass below checks source footprints,
                # door openings and calibrated heights for these interfaces.
                continue
            if i in ramp_meshes or j in ramp_meshes:
                join_incline(i,j);continue
            if geoms[i].distance(geoms[j])>SNAP*u:continue
            bridge_pair = i in bridge_meshes or j in bridge_meshes
            if j <= i or (not bridge_pair and (((i in decks) != (j in decks)) or abs(zs[i] - zs[j]) > DZ)):
                continue
            d, idx = trees[j].query(np.column_stack([cx[off[i]:off[i + 1]], cy[off[i]:off[i + 1]]]))
            keep = np.flatnonzero(d <= SNAP + RES)
            if bridge_pair:
                # Join only boundary contacts with matching measured/profiled height.
                # Unprofiled ground is deliberately left unresolved at a bridge end.
                peer = j if i in bridge_meshes else i
                if (surfs[peer]['kind'] != 'flat' or (peer not in decks and atlas['areas'][int(surfs[peer]['id'].split(':')[1])]['kind'] != 'flat')):
                    continue
                left = off[i]+keep
                right = off[j]+idx[keep]
                boundary = geoms[i if i in bridge_meshes else j].boundary
                bridge_side = left if i in bridge_meshes else right
                import shapely
                near_edge = shapely.dwithin(points(np.column_stack((cx[bridge_side], cy[bridge_side]))*u),boundary,RES*u)
                keep = keep[(np.abs(cell_z[left]-cell_z[right]) <= DZ) & near_edge]
            if not len(keep):
                continue
            left_ids = off[i] + keep
            right_ids = off[j] + idx[keep]
            planar = d[keep]
            dz_ab = cell_z[right_ids] - cell_z[left_ids]
            dist_3d = np.hypot(planar, dz_ab)
            if bridge_pair:
                c_ab = np.maximum(0.4, dist_3d / WALK)
                c_ba = c_ab
            else:
                aisle_step = (surfs[i]['kind'] == 'aisle') or (surfs[j]['kind'] == 'aisle')
                spd_ab = np.where(dz_ab > 0.05, 0.50, np.where(dz_ab < -0.05, STAIR, 1.05 if aisle_step else WALK))
                spd_ba = np.where(dz_ab < -0.05, 0.50, np.where(dz_ab > 0.05, STAIR, 1.05 if aisle_step else WALK))
                c_ab = np.maximum(0.4, dist_3d / spd_ab)
                c_ba = np.maximum(0.4, dist_3d / spd_ba)
                if surfs[i]['kind'] == 'flat' and surfs[j]['kind'] == 'aisle':
                    c_ab = c_ab + 0.8
                elif surfs[j]['kind'] == 'flat' and surfs[i]['kind'] == 'aisle':
                    c_ba = c_ba + 0.8
            add(left_ids, right_ids, c_ab)
            add(right_ids, left_ids, c_ba)
            pairs += 1; seam += 2 * len(keep)
    print(f'  physical contacts {pairs}, links {seam:,} ({time.perf_counter()-t0:.1f} s)')

    c_added = 0
    for ct in contacts:
        ia = by_id.get(str(ct.get('a'))); ib = by_id.get(str(ct.get('b')))
        if ia is None or ib is None or ia == ib:
            continue
        w = float(ct.get('contact_width_m') or 1.0)
        n = max(1, min(int(w / RES), 6))
        d, idx = trees[ib].query(np.column_stack([cx[off[ia]:off[ia + 1]], cy[off[ia]:off[ia + 1]]]))
        keep = np.flatnonzero(d <= 1.2)
        if not len(keep):
            continue
        order = keep[np.argsort(d[keep])][:n]
        a_ids = off[ia] + order
        b_ids = off[ib] + idx[order]
        planar = d[order]
        dz_ab = cell_z[b_ids] - cell_z[a_ids]
        dist_3d = np.hypot(planar, dz_ab)
        spd_ab = np.where(dz_ab > 0.05, 0.50, np.where(dz_ab < -0.05, STAIR, 1.05))
        spd_ba = np.where(dz_ab < -0.05, 0.50, np.where(dz_ab > 0.05, STAIR, 1.05))
        c_ab = np.maximum(0.5, dist_3d / spd_ab)
        c_ba = np.maximum(0.5, dist_3d / spd_ba)
        add(a_ids, b_ids, c_ab); add(b_ids, a_ids, c_ba)
        c_added += len(a_ids)
    print(f'  width-tagged bowl contacts {c_added:,} links ({time.perf_counter()-t0:.1f} s)')

    area_floor = {nd['area_index']: by_id['flat:'+str(nd['area_index'])] for nd in atlas['body_nodes']}
    door_log=doors(MODEL,atlas,by_id,walk_xy,cell_z,cs,off,add)
    (CACHE/'walking-seams.json').write_text(json.dumps(dict(doors=door_log,
        snap_m=SNAP_M,height_m=HEIGHT_M,inclines={fid:sorted(map(int,ramp_joins[fid])) for fid in set(ramp_owner.values())}),indent=2))

    # vomitories and lower entrances, width from the data
    bowl2 = bowl
    bsurf = [x for x in bowl2.get('surfaces') or [] if 'geometry' in x]
    portals_wired = 0
    for po in bowl2.get('portals') or []:
        aid = po.get('aisle_id')
        w = float(po.get('aperture_width_m') or 2.0)
        zl = po.get('lower_landing_m'); zr = po.get('upper_first_row_m')
        if aid is None or zl is None or zr is None:
            continue
        cand = [x for x in bsurf if str(x['id']).startswith(str(aid))]
        if not cand:
            continue
        from shapely.ops import unary_union as _uu
        patch = _uu([shape(x['geometry']) for x in cand])
        if patch.is_empty:
            continue
        pts = []
        for poly in getattr(patch, 'geoms', [patch]):
            if poly.geom_type == 'Polygon':
                pts.extend(poly.exterior.coords)
        pts = np.asarray(pts, float)
        ctr = pts.mean(axis=0)
        dd = pts - ctr
        w2, v2 = np.linalg.eigh(dd.T @ dd)
        axis = v2[:, np.argmax(w2)]
        proj = dd @ axis
        pa = (ctr + axis * proj.min()) / u
        pb = (ctr + axis * proj.max()) / u
        n = max(1, min(int(w / RES), 8))
        ka = np.union1d(np.flatnonzero(np.abs(zs - float(zl)) <= 1.6), list(decks))
        kb = np.union1d(np.flatnonzero(np.abs(zs - float(zr)) <= 1.6), list(decks))
        if not len(ka) or not len(kb):
            continue

        def grab2(ks, pt, want, height):
            out = []
            for k in ks:
                if k in bridge_meshes or k in ramp_meshes: continue
                lo, hi = int(off[k]), int(off[k + 1])
                d2 = np.hypot(cx[lo:hi] - pt[0], cy[lo:hi] - pt[1])
                for i in np.argsort(d2)[:want]:
                    if d2[i] <= 8.0 and abs(cell_z[lo + i]-height) <= 1.6:
                        out.append((float(d2[i]), lo + int(i)))
            out.sort()
            return np.asarray([o[1] for o in out[:want]], np.int64)

        A = grab2(ka, pa, n, zl); B = grab2(kb, pb, n, zr)
        if not len(A) or not len(B):
            continue
        m = min(len(A), len(B))
        c = math.hypot(float(np.linalg.norm(pb - pa)), abs(float(zr) - float(zl))) / STAIR
        add(A[:m], B[:m], c); add(B[:m], A[:m], c)
        portals_wired += 1
    print(f'  bowl portals wired {portals_wired} ({time.perf_counter()-t0:.1f} s)')

    from .vertical_links import bowl_steps, escalators
    step_pairs, step_costs, step_report = bowl_steps(
        atlas, [s['id'] for s in surfs], off, walk_xy, cell_z, STAIR)
    add(step_pairs[:,0], step_pairs[:,1], step_costs)
    print('  named bowl step registration:', step_report, flush=True)
    escalator_pairs, ride_costs, ride_report = escalators(
        atlas, vert, [s['id'] for s in surfs], cs, walk_xy, cell_z, RES, ESC)
    add(escalator_pairs[:,0], escalator_pairs[:,1], ride_costs)
    print('  escalator registration:', ride_report, flush=True)

    src = np.concatenate(src); dst = np.concatenate(dst); cst = np.concatenate(cst)
    pt = np.concatenate(pt)
    # Calibration rechecks these provisionally linked rides against final elevations.
    named_vertical = np.zeros(len(src), dtype=bool)
    named_count = len(step_pairs) + len(escalator_pairs)
    if named_count:
        named_vertical[-named_count:] = True
    order = np.argsort(src, kind='stable')
    src, dst, cst, pt = src[order], dst[order], cst[order], pt[order]
    named_vertical = named_vertical[order]
    ptr = np.zeros(total + 1, np.int64)
    np.add.at(ptr, src + 1, 1)
    ptr = np.cumsum(ptr)

    G = coo_matrix((np.ones(len(src)), (src, dst)), shape=(total, total)).tocsr()
    ncomp, lab = connected_components(G, directed=False)
    sizes = np.bincount(lab); main = int(np.argmax(sizes))
    print(f'  CHECK components {ncomp}, largest {sizes[main]:,} ({sizes[main]/total*100:.1f}%)')
    import sqlite3
    DEM = DEMAND
    seat = {d['seat_id']: d for d in atlas['destinations']}
    con = sqlite3.connect(DEM)
    rows = con.execute('select info from people').fetchall(); con.close()
    seat_cells = []
    for (info,) in rows:
        sp = seat.get(json.loads(info)['seat_id'])
        if not sp:
            continue
        aa = atlas['body_nodes'][sp['body_nodes'][0]]['area_index']
        kk = area_floor.get(aa)
        if kk is None:
            continue
        lo, hi = int(off[kk]), int(off[kk + 1])
        p = np.asarray(sp['xy'], float) / u
        j = int(np.argmin((cx[lo:hi] - p[0]) ** 2 + (cy[lo:hi] - p[1]) ** 2))
        seat_cells.append(lo + j)
    seat_cells = np.asarray(seat_cells)
    inmain = lab[seat_cells] == main
    print(f'  CHECK seats {len(seat_cells):,}; in main component {int(inmain.sum()):,} '
          f'({inmain.mean()*100:.1f}%)')
    if (~inmain).any():
        bad = seat_cells[~inmain]
        zbad = np.round(zs[cs[bad]], 1)
        vals, cnts = np.unique(zbad, return_counts=True)
        order = np.argsort(-cnts)[:6]
        print('  stranded seats by elevation:',
              {float(vals[i]): int(cnts[i]) for i in order})

    np.savez_compressed(CACHE / 'graph.npz', ptr=ptr, idx=dst.astype(np.int32), cost=cst,
                        portal=pt, named_vertical=named_vertical,
                        cell_x=cx, cell_y=cy, cell_area=cs, cell_z=cell_z,
                        off=off, nx=nx, ny=ny, x0=x0, y0=y0,
                        label=lab.astype(np.int32), main=main,
                        surf_id=np.asarray([s['id'] for s in surfs]),
                        units_per_metre=u, res=RES)
    print(f'  graph {total:,} cells, {len(src)/1e6:.2f} M edges ({time.perf_counter()-t0:.1f} s)')


def fields():
    # The base-graph diagnostics and the movement graph share the registered
    # receivers, including the calibrated elevation of outdoor surfaces.
    from .connect import main as connect_source_surfaces
    sinks = connect_source_surfaces()
    g = np.load(CACHE / 'graph.npz')
    ptr, idx, cost = g['ptr'], g['idx'], g['cost']
    n = len(ptr) - 1
    srcs = np.asarray([ids[0] for ids in sinks], np.int32)
    t = time.perf_counter()
    G = csr_matrix((cost.astype(np.float64), idx, ptr), shape=(n, n))
    reverse = G.T.tocsr()
    fld = np.stack([dijkstra(reverse, directed=True, indices=ids, min_only=True).astype(np.float32)
                    for ids in sinks])
    np.save(CACHE / 'fields.npy', fld); np.save(CACHE / 'sources.npy', srcs)
    print(f'  fields {time.perf_counter()-t:.1f} s; reachability '
          f'{[round(float(np.isfinite(fld[i]).mean()), 3) for i in range(len(srcs))]}')


if __name__ == '__main__':
    import sys
    stage = sys.argv[1] if len(sys.argv) > 1 else 'all'
    if stage in ('build', 'all'):
        build()
    if stage in ('fields', 'all'):
        fields()
