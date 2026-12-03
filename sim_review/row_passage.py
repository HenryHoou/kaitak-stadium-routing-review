"""Local passages share physical boundaries even across overlapping seat meshes."""
import json
import numpy as np
import shapely
from shapely.geometry import shape
from numba import njit, types
from numba.typed import Dict, List
from .route_choice import seat_pick


def lane_offsets(xy, z, areas, base, parent, edges, surface_names, atlas, model, anchors):
    """Certify shifted vertices using a disk contained in a source floor polygon.

    A shifted vertex may only touch short level edges. Its disk contains both
    endpoints of each shifted edge, hence the entire straight walking segment.
    """
    n = len(z)
    longest = np.zeros(n, 'f4')
    def include(c, j):
        valid = j >= 0
        c, j = c[valid], j[valid]
        length = np.linalg.norm(xy[c] - xy[j], axis=1)
        length[(areas[c] != areas[j]) | (z[c] != z[j]) | (j < base)] = np.inf
        np.maximum.at(longest, c, length)
        np.maximum.at(longest, j, length)
    for e in range(len(parent)):
        for lo in range(base, n, 250000):
            c = np.arange(lo, min(n, lo+250000))
            include(c, parent[e,c])
    if len(edges):
        include(edges[:,0], edges[:,1])
    longest[anchors] = np.inf
    candidates = np.flatnonzero((longest[base:] <= 1.4) & (longest[base:] > 0)) + base
    groups = np.argsort(areas[candidates], kind='stable')
    ids = candidates[groups]
    grouped = {areas[part[0]]:part for part in np.split(ids, np.flatnonzero(np.diff(areas[ids]))+1) if len(part)}
    units = atlas['model_units_per_metre']
    names = {name:i for i,name in enumerate(surface_names)}
    parts = {}
    for region in json.loads((model/'Local-exit-domains-event-north_end.json').read_bytes())['regions']:
        for part in region['parts']:
            k = names['flat:'+str(atlas['body_nodes'][part['body_node']]['area_index'])]
            parts.setdefault(k, []).append(shape(part['geometry']))
    wide = np.zeros(n, bool)
    for k, verts in grouped.items():
        polygons = parts.get(k, [])
        if not polygons:
            continue
        for max_edge in (.35, .8, 1.4):
            use = verts[(longest[verts] <= max_edge) & ~wide[verts]]
            if not len(use):
                continue
            # Inward buffers with round joins approximate arcs. An extra 3 cm
            # clearance exceeds the GEOS arc approximation at these radii.
            floors = [p.buffer(-(max_edge + .63)*units) for p in polygons]
            floor = shapely.union_all(floors)
            shapely.prepare(floor)
            wide[use] = shapely.intersects_xy(floor, xy[use,0]*units, xy[use,1]*units)
    return wide


@njit(cache=True)
def shifted(c, lane, wide, xy):
    x, y = np.float64(xy[c,0]), np.float64(xy[c,1])
    if lane and wide[c]:
        if lane == 1: x += .6
        elif lane == 2: x -= .6
        elif lane == 3: y += .6
        else: y -= .6
    return np.float32(x), np.float32(y)


@njit(cache=True)
def crossings(x,y,z,nx,ny,nz,keys,ends,j):
    widths=(.6,.6,1.5)
    p=(float(x),float(y),float(z))
    dest=(float(nx),float(ny),float(nz))
    a=np.empty(3,np.int64); b=a.copy(); step=a.copy()
    t=np.full(3,np.inf); inc=t.copy()
    for h in range(3):
        a[h]=int(np.floor(p[h]/widths[h]+.5))
        b[h]=int(np.floor(dest[h]/widths[h]+.5))
        step[h]=np.sign(b[h]-a[h])
        if a[h]!=b[h]:
            delta=dest[h]-p[h]
            t[h]=((a[h]+.5*step[h])*widths[h]-p[h])/delta
            inc[h]=widths[h]/abs(delta)
    while True:
        first=min(t[0],t[1],t[2])
        if not np.isfinite(first): break
        old=a[0]+8192*a[1]+8192**2*a[2]
        direction=0
        for h in range(3):
            if t[h]<=first+1e-12:
                direction+=step[h]*(3**h)
                a[h]+=step[h]
                t[h]=t[h]+inc[h] if a[h]!=b[h] else np.inf
        new=a[0]+8192*a[1]+8192**2*a[2]
        # Low bit identifies direction. XOR 1 is exactly the opposite claim.
        keys.append(min(old,new)*32+2*(abs(direction)-1)+int(new>old))
        ends.append(j)


@njit(cache=True)
def itinerary(c,j,e,base,parent,xy,z,lane,wide):
    keys=[np.int64(0)]; ends=[np.int32(0)]
    while c>=base and j>=0:
        x,y=shifted(c,lane,wide,xy); nx,ny=shifted(j,lane,wide,xy)
        crossings(x,y,z[c],nx,ny,z[j],keys,ends,np.int32(j))
        c=j
        if c>=base: j=parent[e,c]
    return np.array(keys[1:],np.int64),np.array(ends[1:],np.int32)


def state(size):
    keys=List.empty_list(types.int64[::1]); ends=List.empty_list(types.int32[::1])
    empty=np.empty(0,'i8'); end=np.empty(0,'i4')
    for _ in range(size):
        keys.append(empty); ends.append(end)
    return (Dict.empty(types.int64,types.int32),keys,ends,np.zeros(size,'i4'),
            np.full(size,-1,'i8'),np.zeros(size,'i1'),np.zeros(size,'i4'),np.zeros(4,'i8'))


@njit(cache=True)
def conflict(path, claims):
    for key in path:
        if claims.get(key^1,np.int32(0))>0: return key^1
    return -1


@njit(cache=True)
def release(ids, st, cell, start, base, field, ep):
    claims,keys,ends,cursor,_,_,booked,_=st
    for i in ids:
        c=cell[i]
        if c==start[i]:continue
        at=cursor[i]; path=keys[i]; tail=ends[i]
        while at<booked[i]:
            if c>=base and field[ep[i],c]>field[ep[i],tail[at]]:break
            key=path[at]; left=claims[key]-1
            if left: claims[key]=np.int32(left)
            else: del claims[key]
            at+=1
        cursor[i]=at


@njit(cache=True)
def horizon(ends, at):
    limit=min(len(ends),at+16)
    while 0<limit<len(ends) and ends[limit]==ends[limit-1]:limit+=1
    return limit


@njit(cache=True)
def extend(ids,st):
    claims,keys,ends,cursor,_,_,booked,_=st
    for i in ids:
        front=booked[i]
        if front==len(keys[i]) or front-cursor[i]>8:continue
        limit=horizon(ends[i],front)
        part=keys[i][front:limit]
        # A route may double back through its own earlier claim. Count only
        # the other walkers when deciding which direction must wait.
        good=True
        for key in part:
            opposite=key^1
            total=claims.get(opposite,np.int32(0))
            if total>0:
                own=0
                for k in range(cursor[i],front):
                    if keys[i][k]==opposite:own+=1
                if total>own:
                    good=False
                    break
        if good:
            for key in part:claims[key]=np.int32(claims.get(key,np.int32(0))+1)
            booked[i]=limit


@njit(cache=True)
def enter(pending,st,admitted,clock,grid,origin,xy,z,cell,ep,base,parent,field,adaptive,
          seat_row,seat_ptr,target,aisle,bucket,count,stats,wide):
    claims,keys,ends,cursor,wait_on,lanes,booked,metrics=st
    for i in pending:
        c=cell[i]; e=ep[i]
        a=int(np.floor(xy[c,0]/.6+.5))-origin[0]
        b=int(np.floor(xy[c,1]/.6+.5))-origin[1]
        h=int(np.floor(z[c]/1.5+.5))-origin[2]
        if grid[a,b,h]>=2: continue
        if wait_on[i]!=-1 and claims.get(wait_on[i],np.int32(0))>0: continue
        j=stats[i,0]
        if j<0:
            quiet=parent[e,c]; j=quiet
            if adaptive:
                j,quiet=seat_pick(i,c,e,seat_row,seat_ptr,target,aisle,field,parent,xy,z,bucket,count)
            stats[i,0]=j; stats[i,1]=quiet
            keys[i],ends[i]=itinerary(c,j,e,base,parent,xy,z,0,wide)
        limit=horizon(ends[i],0)
        blocker=conflict(keys[i][:limit],claims)
        if blocker!=-1 and wait_on[i]==-1:
            # Check the other four certified offsets before deferring departure.
            for choice in range(4):
                lane=1+(i+choice)%4
                alt,tail=itinerary(c,j,e,base,parent,xy,z,lane,wide)
                alternative_limit=horizon(tail,0)
                if conflict(alt[:alternative_limit],claims)==-1:
                    limit=alternative_limit
                    lanes[i]=lane; keys[i]=alt; ends[i]=tail; blocker=-1
                    metrics[1]+=1
                    break
        if blocker!=-1:
            wait_on[i]=blocker; metrics[0]+=1
            continue
        booked[i]=limit
        for key in keys[i][:limit]:
            claims[key]=np.int32(claims.get(key,np.int32(0))+1)
        if wait_on[i]!=-1:metrics[2]+=1
        grid[a,b,h]+=1
        admitted[i]=clock

