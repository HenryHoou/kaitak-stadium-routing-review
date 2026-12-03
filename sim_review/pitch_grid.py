"""Fine walking cells inside the registered concert-floor polygon, including its holes."""
import json

import numpy as np
import shapely
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra
from scipy.spatial import cKDTree
from shapely.geometry import shape

from .final_build import MODEL


def build(atlas, graph, xy, areas, field, seats):
    domain = json.loads((MODEL/'Local-exit-domains-event-north_end.json').read_bytes())
    pitch = next(r for r in domain['regions'] if r['aisle_id'] == 'concert-floor')
    parts = {g['part'] for g in pitch['exit_areas']}
    if len(parts) != 1:
        raise ValueError('Expected both pitch doors on the occupied concert floor')
    part = pitch['parts'][parts.pop()]
    u = atlas['model_units_per_metre']
    floor = shapely.transform(shape(part['geometry']), lambda q: q/u)
    shapely.prepare(floor)
    level = atlas['body_nodes'][part['body_node']]['elevation_m']
    area = areas[seats[0]]
    if not np.all(areas[seats] == area):
        raise ValueError('Concert floor origins span multiple surface IDs')
    # Align one axis to the actual seat rows. Some source seat approaches
    # pass within centimetres of chairs; an unaligned raster can erase a row.
    inventory={s['seat_id']:s for s in atlas['destinations'] if s['seat_id'].startswith('FLOOR-')}
    tangent=np.subtract(inventory['FLOOR-R100-C002']['xy'],inventory['FLOOR-R100-C001']['xy'])
    tangent/=np.linalg.norm(tangent)
    axes=np.stack((tangent,[-tangent[1],tangent[0]]))
    outline=shapely.get_coordinates(floor)@axes.T
    rows=np.sort(xy[seats]@axes[1]); rows=np.array([np.mean(g) for g in np.split(rows,np.flatnonzero(np.diff(rows)>.025)+1)])
    cross=np.r_[outline[:,1].min()-.1,rows,outline[:,1].max()+.1]
    across=np.concatenate([np.linspace(a,b,max(1,int(np.ceil((b-a)/.32))),endpoint=False) for a,b in zip(cross,cross[1:])])
    along=np.arange(outline[:,0].min()-.1,outline[:,0].max()+.32,.32)
    ix,iy=np.meshgrid(along,across,indexing='ij')
    lattice=np.stack((ix,iy),axis=-1)@axes
    mask=shapely.contains_xy(floor,lattice[:,:,0],lattice[:,:,1])
    pts=lattice[mask]
    size = len(pts)
    lut = np.full(mask.shape,-1,'i4')
    lut[mask] = np.arange(size)
    src, dst = [], []
    def supported(a,b):
        return shapely.covers(floor,shapely.linestrings(np.stack((a,b),axis=1)))
    for dx,dy in [(1,0),(0,1),(1,1),(1,-1)]:
        left = lut[:lut.shape[0]-dx, max(0,-dy):lut.shape[1]-max(0,dy)]
        right = lut[dx:,max(0,dy):lut.shape[1]-max(0,-dy)]
        keep = (left>=0)&(right>=0)
        a,b = left[keep],right[keep]
        keep = supported(pts[a],pts[b])
        src.extend([a[keep],b[keep]]); dst.extend([b[keep],a[keep]])
    src,dst = np.concatenate(src),np.concatenate(dst)
    cost = np.linalg.norm(pts[src]-pts[dst],axis=1)/1.25
    # Connect every coincident receiving cell along both original door lines.
    off = graph['off']; base = np.arange(off[area],off[area+1])
    tree = cKDTree(pts)
    entry,land,exit_index = [],[],[]
    for gate_index,gate in enumerate(pitch['exit_areas']):
        line = shapely.transform(shape(gate['geometry']),lambda q:q/u)
        strip = line.buffer(.7)
        candidates = base[shapely.intersects_xy(strip,*xy[base].T)]
        count = len(land)
        for k in candidates:
            for a in tree.query_ball_point(xy[k],.66):
                if supported(pts[a:a+1],xy[k:k+1])[0]:
                    entry.append(a);land.append(k);exit_index.append(gate_index)
        if len(land)==count: raise ValueError('No supported landing at '+gate['id'])
    entry,land = np.asarray(entry),np.asarray(land)
    crossing = np.maximum(.01,np.linalg.norm(pts[entry]-xy[land],axis=1)/1.25)
    # The station field supplies downstream cost at each individual landing.
    # A reversed shortest-path solve on this small mesh is needed only at setup.
    landings, back = np.unique(land,return_inverse=True)
    local_fields=[]; local_parents=[]
    start=len(xy); sink=size+len(landings)
    for e in range(len(field)):
        receiver=field[e,landings]
        ok=np.isfinite(receiver)
        r=np.r_[dst,size+back,np.full(ok.sum(),sink)]
        c=np.r_[src,entry,size+np.flatnonzero(ok)]
        v=np.r_[cost,crossing,receiver[ok]]
        reverse=csr_matrix((v,(r,c)),shape=(sink+1,sink+1))
        dist,parent=dijkstra(reverse,indices=sink,return_predecessors=True)
        nxt=parent[:size].copy(); outside=nxt>=size; inside=(nxt>=0)&~outside
        nxt[outside]=landings[nxt[outside]-size];nxt[inside]+=start
        local_fields.append(dist[:size]);local_parents.append(nxt)
    # Preserve exact individual origins. Validate the short first segment too.
    lengths, near = tree.query(xy[seats],k=16)
    first=np.full((len(field),len(seats)),-1,'i4')
    local_fields=np.asarray(local_fields,'f4')
    for col in range(near.shape[1]):
        rows=np.flatnonzero(np.any(first<0,axis=0))
        if not len(rows):break
        j=near[rows,col]
        good=(lengths[rows,col]<.75)&supported(xy[seats[rows]],pts[j])
        for e in range(len(field)):
            use=good & (first[e,rows]<0) & np.isfinite(local_fields[e,j])
            first[e,rows[use]]=j[use]+start
    s=np.r_[src,entry]; order=np.argsort(s,kind='stable')
    return dict(points=pts.astype('f4'), level=level,area=area,first=first,
                field=np.asarray(local_fields,'f4'),parent=np.asarray(local_parents,'i4'),
                ptr=np.r_[0,np.cumsum(np.bincount(s,minlength=size))],
                idx=np.r_[dst+start,land][order].astype('i4'),cost=np.r_[cost,crossing][order].astype('f4'),
                portal=np.r_[np.zeros(len(src),bool),np.ones(len(entry),bool)][order],
                landing_count=len(landings), exit_index=np.asarray(exit_index, dtype='i4'),
                edges=(src, dst, cost, entry, landings, back, crossing))
