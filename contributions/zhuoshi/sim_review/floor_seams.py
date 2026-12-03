"""Compile registered planar interfaces to ordinary bidirectional walking edges."""
import json
from collections import defaultdict

import numpy as np
import shapely
from shapely.geometry import LineString, shape
from scipy.spatial import cKDTree


SNAP_M = 2.4
HEIGHT_M = .35


def doors(model, atlas, by_id, xy, z, area, off, add):
    root=model.parent/'source'
    raw=json.loads((root/'Source-interfaces.json').read_bytes())['same_ordinal_door_interfaces']
    native=json.loads((root/'Native-model.json').read_bytes())
    features={f['id']:f for f in native['features']}
    public=json.loads((model/'Public-floor-areas.json').read_bytes())
    levels={f['level_id']:f for f in public['floors']}
    units=atlas['model_units_per_metre']
    def metres(g):return shapely.transform(g,lambda q:q/units)
    def geometry(row):return metres(shape(row['geometry']))
    floors={by_id['flat:'+str(n['area_index'])]:atlas['areas'][n['area_index']] for n in atlas['body_nodes']}
    footprints={k:geometry(f) for k,f in floors.items()}
    for p in footprints.values():shapely.prepare(p)
    keys=np.asarray(list(floors));tree=shapely.STRtree([footprints[k] for k in keys])
    gates=defaultdict(list)
    for t in atlas['transfers']:
        if t['kind']=='door':
            gates[t['reference_id']].append(t)
    pieces={r['gate_id'] for r in raw}
    for ref in gates.keys()-pieces:
        raw.extend(dict(gate_id=ref,source_line=line,candidates=[]) for line in features.get(ref,{}).get('lines',[]))
    unit_cache={};grid_trees={};result=[];pairs=set()
    public_masks={k:geometry(row) for k,row in levels.items()}
    overlaps = 0
    # Flat components within a level are already dissolved in the source.
    # Stitch shared walkable edges between separately drawn sheets as well.
    # Their common strip must be present in the floor outlines (including holes).
    height_range={k:(float(z[off[k]:off[k+1]].min()),float(z[off[k]:off[k+1]].max())) for k in keys}
    for ix,i in enumerate(keys):
        fa=footprints[i]
        for jx in tree.query(fa,predicate='intersects'):
            if jx<=ix:continue
            j=keys[jx];fb=footprints[j]
            if max(height_range[i][0],height_range[j][0])>min(height_range[i][1],height_range[j][1])+HEIGHT_M:continue
            li,lj=floors[i]['profile'].get('level_id'),floors[j]['profile'].get('level_id')
            overlap=fa.intersection(fb)
            if overlap.area>0 and (not li or not lj or li==lj):
                # Join only cells within the common footprint. A thin wall or
                # gap between nearby outlines needs an explicit mapped opening.
                left=np.arange(off[i],off[i+1]); right=np.arange(off[j],off[j+1])
                a,b=overlap_steps(overlap,xy,z,left,right)
                if len(a):
                    dt=np.maximum(.01,np.hypot(np.linalg.norm(xy[a]-xy[b],axis=1),z[a]-z[b])/1.25)
                    add(a,b,dt,False);add(b,a,dt,False)
                    overlaps+=len(a)
            common=shapely.line_merge(fa.boundary.intersection(fb.boundary))
            for piece in shapely.get_parts(common):
                if piece.geom_type=='LineString' and piece.length>=.55:
                    raw.append(dict(gate_id=f'shared:{i}:{j}',source_line=(shapely.get_coordinates(piece)*units).tolist(),
                        candidates=[],floor_pair=(i,j)))
    def unit(fid):
        if fid not in unit_cache:
            f=features[fid]
            tri=np.asarray(f['vertices'])[np.asarray(f['faces'])]/units
            unit_cache[fid]=shapely.coverage_union_all(shapely.polygons(tri))
        return unit_cache[fid]
    def nearby(k,points):
        if k not in grid_trees:grid_trees[k]=cKDTree(xy[off[k]:off[k+1]])
        return grid_trees[k].query_ball_point(points,SNAP_M)
    for raw_gate in raw:
        ref=raw_gate['gate_id'];line=LineString(np.asarray(raw_gate['source_line'])/units)
        if line.length<1e-5:continue
        samples=shapely.get_coordinates(shapely.line_interpolate_point(line,np.linspace(0,line.length,max(2,int(np.ceil(line.length/.30))+1))))
        options=[];known=gates.get(ref,[])
        for t in known:
            i,j=(by_id['flat:'+str(atlas['body_nodes'][t[key]]['area_index'])] for key in ('a','b'))
            options.append((i,j,footprints[i],footprints[j],metres(shape(t['centre_geometry'])),None,None))
        if 'floor_pair' in raw_gate:
            i,j=raw_gate['floor_pair'];fa,fb=footprints[i],footprints[j]
            window=shapely.box(*line.buffer(SNAP_M+.1).bounds)
            options.append((i,j,fa,fb,fa.intersection(window).union(fb.intersection(window)),None,None))
        elif not known:
            # Recover door pieces omitted from the route atlas only where BOTH
            # source units, public floor masks and operational surfaces agree.
            hits=keys[tree.query(line,predicate='dwithin',distance=SNAP_M)]
            for c in raw_gate['candidates']:
                sides=[]
                for fid,lid in zip(c['area_ids'],c['level_ids']):
                    choices=[]
                    if fid in features and lid in levels:
                        face=unit(fid).intersection(public_masks[lid]).intersection(line.buffer(SNAP_M+.2))
                        for k in hits:
                            prof=floors[k]['profile'];h=levels[lid]['elevation_m']
                            if prof.get('level_id',lid)!=lid or abs(prof.get('height_m',h)-h)>HEIGHT_M:continue
                            part=face.intersection(footprints[k])
                            if not part.is_empty and part.area>1e-5:choices.append((k,part,h))
                    sides.append(choices)
                for i,a,ha in sides[0]:
                    for j,b,hb in sides[1]:
                        # The source gate can cut a narrow wall, only inside the
                        # door line's ends. Public masks govern both approaches.
                        options.append((i,j,a,b,shapely.union_all([a,b,line.buffer(.20,cap_style='flat')]),ha,hb))
        seen=set();continuous=False
        for i,j,fa,fb,support,ha,hb in options:
            aa=nearby(i,samples);bb=nearby(j,samples)
            def select(neigh,k,g,h):
                nodes=np.unique(np.concatenate([np.asarray(n,int) for n in neigh]))+off[k]
                valid=shapely.intersects_xy(g,*xy[nodes].T)
                if h is not None and floors[k]['profile']['kind']=='constant':valid&=abs(z[nodes]-h)<=HEIGHT_M
                return nodes[valid]
            left=select(aa,i,fa,ha);right=select(bb,j,fb,hb)
            if not len(left) or not len(right):continue
            ix,iy=cKDTree(xy[left]).sparse_distance_matrix(cKDTree(xy[right]),SNAP_M,output_type='coo_matrix').nonzero()
            a,b=left[ix],right[iy];valid=(a!=b)&(abs(z[a]-z[b])<=HEIGHT_M)
            a,b=a[valid],b[valid]
            seg=shapely.linestrings(np.stack((xy[a],xy[b]),axis=1))
            shapely.prepare(support)
            # Independently registered sheets can place their common edge half
            # a cell away from the App stroke. Keep the original line's ends.
            threshold=line if i==j else line.buffer(.45,cap_style='flat')
            valid=shapely.intersects(seg,threshold)&shapely.covers(support,seg)
            for v,w in zip(a[valid],b[valid]):seen.add(tuple(sorted((int(v),int(w)))))
            continuous|=i==j and bool(np.any(valid))
        pairs.update(seen)
        result.append(dict(id=ref,width_m=round(line.length,2),cell_pairs=len(seen),same_surface=bool(continuous),
            status='connected' if seen else 'no supported public crossing on both sides'))
    if pairs:
        a,b=np.array(sorted(pairs)).T
        dt=np.hypot(np.linalg.norm(xy[a]-xy[b],axis=1),z[a]-z[b])/1.25
        add(a,b,dt,False);add(b,a,dt,False)
    print(f'  planar overlap pairs on compatible floors: {overlaps}', flush=True)
    return result


def overlap_steps(overlap, xy, z, left, right):
    """Coincident drawings need a continuous shared walkable strip and compatible height."""
    shapely.prepare(overlap)
    left = left[shapely.intersects_xy(overlap, *xy[left].T)]
    right = right[shapely.intersects_xy(overlap, *xy[right].T)]
    if not len(left) or not len(right):
        return left[:0], right[:0]
    # One nearest receiving cell per center in either direction keeps the
    # contact distributed across the overlap without multiplying route choices.
    limit = .90
    def nearest(a, b):
        distance, index = cKDTree(xy[b]).query(xy[a], distance_upper_bound=limit)
        good = np.isfinite(distance)
        return a[good], b[index[good]]
    a1, b1 = nearest(left, right)
    b2, a2 = nearest(right, left)
    a, b = np.unique(np.column_stack((np.r_[a1,a2],np.r_[b1,b2])),axis=0).T
    level = np.abs(z[a]-z[b]) <= HEIGHT_M
    a,b = a[level], b[level]
    same = np.all(xy[a]==xy[b],axis=1)
    supported = same.copy()
    segments = shapely.linestrings(np.stack((xy[a[~same]],xy[b[~same]]),axis=1))
    supported[~same] = shapely.covers(overlap, segments)
    return a[supported], b[supported]


def calibrated_graph(graph, atlas, xy, z, model, cache):
    """Link the final ground/bridge elevations used by both routing and movement."""
    import os
    from pathlib import Path
    target=cache/'registered-edges.npz'
    stored={k:graph[k] for k in ('ptr','idx','cost','portal','cell_area','off','surf_id')}
    area=stored['cell_area'];names=stored['surf_id'];off=stored['off']
    src=np.repeat(np.arange(len(xy),dtype='i4'),np.diff(stored['ptr']))
    dst=stored['idx']
    # Replace the provisional planar pass; keep the incline and facility graph.
    flat=np.char.startswith(names,'flat:')
    old_walk=(~stored['portal'])&flat[area[src]]&flat[area[dst]]&(area[src]!=area[dst])
    if 'named_vertical' not in graph:
        raise ValueError('Rebuild the base graph with python -m sim_review.final_build all to register vertical links.')
    vertical=json.loads((model/'Vertical-assembly.json').read_bytes())
    # The ground datum can change after the provisional compile. Revalidate
    # ordinary floor/incline contacts and re-register the dedicated ride edges.
    inclined = {sid for f in vertical['flights'] if f['kind'] in ('stairs','steps','ramp')
                for sid in f['surface_ids']}
    inclined.update(sid for t in atlas['transfers'] if t['kind']=='bowl_incline'
                    for sid in t.get('source_surface_ids',[]))
    incline = np.isin(names, list(inclined))
    ramp_contact = ((incline[area[src]] & flat[area[dst]]) | (flat[area[src]] & incline[area[dst]]))
    bad_height = ~stored['portal'] & ramp_contact & (np.abs(z[src]-z[dst]) > HEIGHT_M)
    keep=~old_walk & ~graph['named_vertical'] & ~bad_height
    left=[src[keep]];right=[dst[keep]];cost=[stored['cost'][keep]];portal=[stored['portal'][keep]]
    def add(a,b,w,p=False):
        left.append(a);right.append(b);cost.append(w);portal.append(np.full(len(a),p,bool))
    report=doors(model,atlas,{s:i for i,s in enumerate(names)},xy,z,area,off,add)
    # Sloping outside surfaces may meet ordinary stairs at ground elevations
    # unavailable until the exterior height field is registered.
    from .vertical_links import bowl_steps, escalators
    from .final_build import RES, ESC, STAIR
    pairs, step_costs, step_report = bowl_steps(atlas, names, off, xy, z, STAIR)
    add(pairs[:,0], pairs[:,1], step_costs, True)
    pairs, ride_costs, ride_report = escalators(atlas, vertical, names, area, xy, z, RES, ESC)
    add(pairs[:,0], pairs[:,1], ride_costs, True)
    catalog={s['id']:s for s in vertical['surfaces']}
    owner={s:i for i,s in enumerate(names)}
    floor_keys=np.flatnonzero(flat)
    units=atlas['model_units_per_metre']
    polygons=[shape(atlas['areas'][int(names[k][5:])]['geometry']) for k in floor_keys]
    floor_tree=shapely.STRtree(polygons); loc={}
    heights={}
    for flight in vertical['flights']:
        if flight['kind'] not in ('stairs','steps','ramp'):continue
        terminals = [shape(end['geometry']) for end in flight.get('terminal_areas', []) if end.get('geometry')]
        if not terminals and flight['kind'] == 'ramp':
            terminals = [shape(catalog[sid]['geometry']) for sid in flight['surface_ids']
                         if sid in catalog and catalog[sid].get('geometry')]
        for terminal in terminals:
            for ix in floor_tree.query(terminal,predicate='dwithin',distance=.4*units):
                k=floor_keys[ix];floor=polygons[ix]
                for sid in flight['surface_ids']:
                    if sid not in owner:continue
                    v=owner[sid]; ramp=shape(catalog[sid]['geometry'])
                    if ramp.distance(terminal)>.35*units:continue
                    ids=np.arange(off[v],off[v+1])
                    ids=ids[shapely.intersects_xy(terminal.buffer(.65*units),*(xy[ids]*units).T)]
                    if not len(ids):continue
                    if k not in loc:loc[k]=cKDTree(xy[off[k]:off[k+1]])
                    ds,nb=loc[k].query(xy[ids],k=min(12,off[k+1]-off[k]),distance_upper_bound=SNAP_M)
                    if ds.ndim==1:ds=ds[:,None];nb=nb[:,None]
                    ii,jj=np.nonzero(np.isfinite(ds));a=ids[ii];b=nb[ii,jj]+off[k]
                    ok=np.abs(z[a]-z[b])<=HEIGHT_M;a,b=a[ok],b[ok]
                    if not len(a):continue
                    window=shapely.box(*terminal.buffer(SNAP_M*units).bounds)
                    support=floor.intersection(window).union(ramp).buffer(.015*units)
                    seg=shapely.linestrings(np.stack((xy[a],xy[b]),axis=1)*units)
                    ok=shapely.covers(support,seg);a,b=a[ok],b[ok]
                    if len(a):
                        dt=np.maximum(.01,np.hypot(np.linalg.norm(xy[a]-xy[b],axis=1),z[a]-z[b])/1.25)
                        add(a,b,dt);add(b,a,dt)
                        heights.setdefault(flight['id'],set()).add(int(k))
    a=np.concatenate(left);b=np.concatenate(right);v=np.concatenate(cost);p=np.concatenate(portal)
    order=np.lexsort((p,v,b,a));a,b,v,p=a[order],b[order],v[order],p[order]
    take=np.r_[True,(a[1:]!=a[:-1])|(b[1:]!=b[:-1])]
    edges=dict(ptr=np.r_[0,np.bincount(a[take],minlength=len(xy)).cumsum()],idx=b[take].astype('i4'),
               cost=v[take].astype('f4'),portal=p[take])
    temp=target.with_suffix('.new.npz')
    np.savez(temp,**edges);os.replace(temp,target)
    path=cache/'walking-seams.json';details=json.loads(path.read_bytes());details['doors']=report
    details['escalators'] = ride_report
    details['named_bowl_steps'] = step_report
    details['rejected_incline_contacts_after_height_calibration'] = int(bad_height.sum())
    for fid,ks in heights.items():details['inclines'][fid]=sorted(set(details['inclines'].get(fid,[]))|ks)
    path.write_text(json.dumps(details,indent=2))
    return edges
