"""Use the prepared, section-local walking route first, then meter its concourse handoff."""
import json
import sqlite3
from collections import defaultdict

import numpy as np
import shapely
from numba import njit
from scipy.spatial import cKDTree
from shapely.geometry import LineString, shape

from .final_build import MODEL, RES
from .flow_model import DEMAND


def departure_queues(ready, anchor, choices, endpoint, field):
    """Queue only assignments served by the spectator's registered handoff."""
    queues = []
    for a, valid in enumerate(choices):
        members = np.flatnonzero(anchor == a)
        served = np.isfinite(field[:, np.asarray(valid, dtype=int)]).any(axis=1)
        has_route = served[endpoint[members]]
        ready[members[~has_route]] = np.inf
        admitted = members[has_route]
        queues.append(admitted[np.argsort(ready[admitted], kind="stable")])
    return queues


def plan(people, atlas, grid_graph, xy, z, bowl, release, endpoint, field, dest):
    domains=json.loads((MODEL/'Local-exit-domains-event-north_end.json').read_bytes())
    regions={r['aisle_id']:r for r in domains['regions']}
    access=json.loads((MODEL/'Bowl-access.json').read_bytes())
    widths=defaultdict(list)
    for s in access['surfaces']:
        if s.get('kind')=='complete_aisle_tread' and s.get('original_width_m',0)>0:
            widths[s['aisle_id']].append(s['original_width_m'])
    for s in access['portals']+access['lower_portals']:
        if s.get('aperture_width_m',0)>0:widths[s['aisle_id']].append(s['aperture_width_m'])

    names={s:i for i,s in enumerate(grid_graph['surf_id'])}
    off=grid_graph['off'];units=atlas['model_units_per_metre']
    gates={};anchors={};choices=[];trees={};shapes={}
    gate=np.full(len(bowl),-1,'i4');anchor=gate.copy();distance=np.zeros(len(bowl))
    max_snap=0.
    with sqlite3.connect(DEMAND.as_uri()+'?mode=ro',uri=True) as db:
        for i,(seat,jdata) in enumerate(db.execute("select json_extract(info,'$.seat_id'), json_extract(journey,'$.local_exit') from people order by rowid")):
            if not bowl[i]:continue
            assert seat==people[i]['seat_id']
            local=json.loads(jdata);ex=local['exit'];aid=ex['aisle_id'];body=ex['body_node']
            reg=regions[aid]
            if int(seat.split('-')[0]) not in reg['sections']:raise ValueError((seat,aid))
            gate[i]=gates.setdefault(aid,len(gates))
            distance[i]=local['length_m']
            point=tuple(ex['xy_m']);key=(aid,body,point)
            if key not in anchors:
                area=names['flat:'+str(atlas['body_nodes'][body]['area_index'])]
                if area not in trees:
                    trees[area]=cKDTree(xy[off[area]:off[area+1]])
                if (aid,body) not in shapes:
                    contacts=[]
                    for record in reg['exit_areas']:
                        part=reg['parts'][record['part']]
                        if part['body_node']!=body:continue
                        aperture=shape(record['geometry'])
                        if aperture.geom_type.endswith('LineString'):aperture=aperture.buffer(1.2*units)
                        contacts.append((aperture.buffer(.0001*units),shape(part['geometry']).buffer(.0001*units)))
                    shapes[aid,body]=contacts
                # Use only actual receiving cells on the named floor and contact.
                # The short final approach must fit in the original walking part.
                ids=off[area]+np.asarray(trees[area].query_ball_point(point,2.4),dtype=int)
                ids=ids[np.argsort(np.linalg.norm(xy[ids]-point,axis=1),kind='stable')]
                valid=[]
                for k in ids:
                    if abs(z[k]-ex['height_m'])>.35:continue
                    segment=LineString(np.asarray([point,xy[k]])*units)
                    if any(ap.covers(segment.boundary.geoms[-1] if not segment.boundary.is_empty else shapely.Point(xy[k]*units)) and part.covers(segment)
                           for ap,part in shapes[aid,body]):
                        valid.append(int(k))
                if valid:
                    max_snap=max(max_snap,float(np.linalg.norm(xy[valid[0]]-point)))
                anchors[key]=len(choices);choices.append(valid)
            anchor[i]=anchors[key]
    rates=np.array([min(widths[name]) for name in gates])
    if np.any(rates<=0):raise ValueError('Missing positive aisle width')
    # Assume 1.25 m/s over the stored local 3-D distance and one person/s per metre.
    ready=release+distance/1.25
    # A missing landing or onward route is permanent for this graph. Keep the
    # spectator in the census, outside the FIFO used for reachable handoffs.
    queues=departure_queues(ready,anchor,choices,endpoint,field)
    # Preserve the side of approach across the opening. Each seat gets a
    # transverse preference, with occupied cells available as a second choice.
    origins={s['seat_id']:s['xy'] for s in atlas['destinations']}
    preferred=np.zeros(len(bowl),'i4')
    used_landing=np.full(len(bowl),-1,'i4')
    for a,valid in enumerate(choices):
        if not valid:
            choices[a]=np.empty(0,dtype=int)
            continue
        points=xy[valid]
        _,axes=np.linalg.eigh(np.cov(points.T)) if len(valid)>1 else (None,np.eye(2))
        direction=axes[:,-1]
        choices[a]=np.asarray(valid)[np.argsort(points@direction,kind='stable')]
        members=np.flatnonzero(anchor==a)
        incoming=np.array([origins[people[i]['seat_id']] for i in members])@direction
        ordered=members[np.argsort(incoming,kind='stable')]
        preferred[ordered]=np.arange(len(ordered))*len(valid)//len(ordered)
    ptr=np.cumsum([0]+[len(q) for q in queues]);ids=np.concatenate(queues)
    cptr=np.cumsum([0]+[len(q) for q in choices]);cells=np.concatenate(choices)
    summary=dict(bowl=int(bowl.sum()),aisles=len(gates),registered_anchors=len(anchors),max_nearest_cell_offset_m=max_snap,
                 anchors_without_supported_landing=sum(len(c)==0 for c in choices),
                 unserved_assignments=int(np.sum(bowl & ~np.isfinite(ready))),
                 speed_m_s=1.25,release_basis='Prepared seat approach time and physical landing occupancy; no door service clock',
                 width_range_m=[float(min(rates)),float(max(rates))],distance_m_percentiles=np.percentile(distance[bowl],[0,50,95,100]).tolist())
    (dest/'gate-plan.json').write_text(json.dumps(summary,indent=2))
    np.savez_compressed(dest/'gate-assignments.npz',seat=[p['seat_id'] for p in people],aisles=list(gates),gate=gate,anchor=anchor,
                        distance_m=distance,ready_s=ready,rate=rates,anchor_ids=cells,anchor_ptr=cptr)
    return ready,(ids,ptr[1:],ptr[:-1].copy(),anchor,cptr,cells,preferred,used_landing)


@njit(cache=True)
def discharge(clock,ready,queues,endpoint,field,xy,z,grid,origin,cell,x,y,height,admitted,exited):
    order,end,head,anchor,ptr,landing,preferred,used_landing=queues
    for g in range(len(head)):
        while head[g]<end[g]:
            i=order[head[g]]
            if ready[i]>clock:break
            chosen=-1
            best=1e10
            for at in range(ptr[anchor[i]],ptr[anchor[i]+1]):
                k=landing[at]
                if not np.isfinite(field[endpoint[i],k]):continue
                b=(int(np.floor(xy[k,0]/RES+.5))-origin[0],int(np.floor(xy[k,1]/RES+.5))-origin[1],int(np.floor(z[k]/1.5+.5))-origin[2])
                used=grid[b]
                score=abs(at-ptr[anchor[i]]-preferred[i])+used*(ptr[anchor[i]+1]-ptr[anchor[i]])
                if used<2 and score<best:
                    best=score;chosen=k
            if chosen<0:
                break
            b=(int(np.floor(xy[chosen,0]/RES+.5))-origin[0],int(np.floor(xy[chosen,1]/RES+.5))-origin[1],int(np.floor(z[chosen]/1.5+.5))-origin[2])
            grid[b]+=1;used_landing[i]=chosen
            cell[i]=chosen;x[i],y[i]=xy[chosen];height[i]=z[chosen]
            admitted[i]=clock;exited[i]=clock
            head[g]+=1
