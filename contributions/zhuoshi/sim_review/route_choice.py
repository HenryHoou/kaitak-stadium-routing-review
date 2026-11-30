"""Destination-preserving alternatives on the existing directed circulation graph."""
import json

import numpy as np
from numba import njit
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra

from .final_build import CACHE, OUT


def station_fields(grid, walk, edges, fields):
    """Return bypass and via-bridge costs, each with legal forward successors."""
    n = int(walk['base_count'])
    xy = walk['xy'][:n]
    areas = grid['cell_area']
    src = np.repeat(np.arange(n, dtype='i4'), np.diff(grid['ptr']))
    dst = grid['idx']
    cost = grid['cost']
    ends = json.loads((OUT / 'repair-evidence.json').read_bytes())['bridges']
    named = grid['surf_id'].tolist()
    times = np.full((4, n), np.inf, 'f4')
    following = np.full((4, n), -1, 'i4')
    approaches = np.zeros((2, n), bool)
    bridge_links = edges['bridges']
    for e, suffix in enumerate(('9418', '8403')):
        near, far = [p for p in ends if p['bridge'].endswith(suffix)]
        area = named.index(near['bridge'])
        inside = areas == area
        ordinary = ~inside[src] & ~inside[dst]
        other = ~inside[bridge_links[:, 0]] & ~inside[bridge_links[:, 1]]
        a = np.r_[src[ordinary], bridge_links[other, 0]]
        b = np.r_[dst[ordinary], bridge_links[other, 1]]
        weights = np.r_[cost[ordinary], edges['bridge_cost'][other]]
        # Keep the minimum when registered landing links coincide.
        def graph(a, b, weights, size):
            order = np.lexsort((weights, a, b))
            a, b, weights = a[order], b[order], weights[order]
            keep = np.r_[True, (a[1:] != a[:-1]) | (b[1:] != b[:-1])]
            return csr_matrix((weights[keep], (b[keep], a[keep])), shape=(size, size))
        sinks = np.flatnonzero(fields[e, :n] == 0)
        bypass, bp, _ = dijkstra(graph(a, b, weights, n), indices=sinks,
                                  min_only=True, return_predecessors=True)
        times[2*e], following[2*e] = bypass, bp
        # Directed phases: approach the venue end, cross the footprint, then
        # resume the bypass field at the station-side landing. The virtual sink
        # carries the actual onward walk time and is never traversed by a person.
        i, j = bridge_links.T
        entry = ~inside[i] & inside[j] & (np.linalg.norm(xy[j]-xy[far['bridge_node']],axis=1)<8)
        exit_ = inside[i] & ~inside[j] & (np.linalg.norm(xy[i]-xy[near['bridge_node']],axis=1)<8) & np.isfinite(bypass[j])
        ii = inside[src] & inside[dst]
        exit_nodes, landing, exit_cost = i[exit_], j[exit_], edges['bridge_cost'][exit_]+bypass[j[exit_]]
        a = np.r_[a, src[ii], i[entry], exit_nodes]
        b = np.r_[b, dst[ii], j[entry], np.full(len(exit_nodes),n)]
        weights = np.r_[weights, cost[ii], edges['bridge_cost'][entry], exit_cost]
        via, vp = dijkstra(graph(a,b,weights,n+1), indices=n, return_predecessors=True)
        for v in np.unique(exit_nodes):
            if vp[v] == n:
                picks = np.flatnonzero(exit_nodes == v)
                vp[v] = landing[picks[np.argmin(exit_cost[picks])]]
        times[2*e+1], following[2*e+1] = via[:n], vp[:n]
        # A choice is offered only on the mapped approach surface, close to
        # the venue landing in both plan and walking distance.
        site = (areas==areas[far['landing_node']]) & (np.linalg.norm(xy-xy[far['landing_node']],axis=1)<=60)
        options = np.isfinite(bypass) & np.isfinite(via[:n]) & site
        approaches[e,options] = ((via[:n][options]-via[far['landing_node']] <= 60)
                                  & (np.abs(via[:n][options]-bypass[options]) <= 100))
        for c in np.flatnonzero(approaches[e]):
            # While both alternatives still share the same approach the crowd
            # cannot observe a difference. Wait for a spatially distinct fork.
            a = ahead(c,times[2*e],following[2*e],8.)
            b = ahead(c,times[2*e+1],following[2*e+1],8.)
            approaches[e,c] = np.linalg.norm(xy[a]-xy[b]) >= 3.
    return times, following, approaches


@njit(cache=True)
def ahead(c, field, parent, seconds):
    start=field[c]
    for _ in range(100):
        j=parent[c]
        if j<0 or field[j]>=field[c] or start-field[c]>=seconds:break
        c=j
    return c


@njit(cache=True)
def delay(c, field, parent, bucket, count, limit):
    """Extra walking seconds implied by the locally visible occupied space."""
    elapsed=0.
    extra=0.
    for _ in range(320):
        j=parent[c]
        if j<0 or field[c]<=field[j]:break
        dt=min(limit-elapsed, field[c]-field[j])
        rho=count[bucket[c]]/4.
        if rho>0:
            ratio=max(.35,1-np.exp(-1.913*(1/rho-1/5.4)))
            extra+=dt*(1/ratio-1)
        elapsed+=dt
        if elapsed>=limit:break
        c=j
    return extra


@njit(cache=True)
def seat_pick(i,c,e,seat_row,seat_ptr,target,aisle,field,parent,xy,z,bucket,count):
    lo,hi=seat_ptr[seat_row[i]],seat_ptr[seat_row[i]+1]
    best=np.inf;no_traffic=np.inf;selected=parent[e,c];free_pick=selected
    for q in range(lo,hi):
        j=target[q]
        if not np.isfinite(field[e,j]):continue
        # A fixed Gumbel utility draw per spectator and aisle. Duplicate
        # triangulation contacts for that aisle share the very same preference.
        h=np.uint32((i+1)*2654435761) ^ np.uint32((aisle[q]+1)*2246822519)
        h=np.uint32((h^(h>>16))*3266489917)
        u=(float(h)+.5)/4294967296.
        bias=4.*np.log(-np.log(u))
        dist=((xy[j,0]-xy[c,0])**2+(xy[j,1]-xy[c,1])**2+(z[j]-z[c])**2)**.5
        base=field[e,j]+max(.01,dist/1.25)+bias
        if base<no_traffic:no_traffic=base;free_pick=j
        score=base+delay(j,field[e],parent[e],bucket,count,12.)
        if score<best:best=score;selected=j
    return selected,free_pick
