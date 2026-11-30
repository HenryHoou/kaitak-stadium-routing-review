"""Attach the source-local floor polygons and their landings to the operational raster."""
import collections
import json
import numpy as np
import shapely
from scipy.spatial import cKDTree
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from shapely.geometry import Point, LineString, shape
from shapely.strtree import STRtree
from .final_build import CACHE, MODEL, OUT, ENDPOINTS, EXTRA, ORIGIN_KEY

def main(choice_edges=False):
    g=np.load(CACHE/'graph.npz')
    a=json.loads((MODEL/'Arrival-event-north_end-area-atlas.json').read_bytes())
    local=json.loads((MODEL/'Local-exit-domains-event-north_end.json').read_bytes())
    u=a['model_units_per_metre']; off=g['off']; owner={s:i for i,s in enumerate(g['surf_id'])}
    base=np.column_stack((g['cell_x'],g['cell_y'])); n=len(base)
    z=g['cell_z'].copy(); areas=g['cell_area']
    xx=[]; zz=[]; aa=[]; edges=[]; tags=[]; seatnodes={}
    def node(p,h,k):
        j=n+len(xx);xx.append(np.asarray(p)/u);zz.append(h);aa.append(k);return j
    def edge(i,j,kind=0,both=True):
        if i==j:return
        edges.append((i,j));tags.append(kind)
        if both:edges.append((j,i));tags.append(kind)
    def area(body):return owner['flat:'+str(a['body_nodes'][body]['area_index'])]
    sit={s['seat_id']:s for s in a['destinations']}
    joins=collections.defaultdict(list)
    for sid,choices in local['seat_candidates'].items():
        for c in choices:
            for part in c['parts']: joins[c['aisle_id'],part].append(sid)
    profiles={r['transfer_index']:r['points_xyz_m'] for r in json.loads((MODEL/'Arrival-event-north_end-transfer-profiles.json').read_bytes())['records']}
    choices=[]; aisle_names=[]
    exits=[]; source_transfers=0
    for reg in local['regions']:
        aid=reg['aisle_id']; aisle_names.append(aid)
        portals=collections.defaultdict(list)
        for i,conn in enumerate(reg['transfers']):
            tr=a['transfers'][conn['transfer_index']]
            for end in ('a','b'):portals[conn[end]].append((i,end,tr[end+'_xy']))
        links={}; exitpolys=collections.defaultdict(list)
        for r in reg['exit_areas']:exitpolys[r['part']].append(shape(r['geometry']))
        for pi,part in enumerate(reg['parts']):
            if not (joins[aid,pi] or portals[pi] or exitpolys[pi]):continue
            body=part['body_node']; k=area(body);h=a['body_nodes'][body]['elevation_m']
            poly=shape(part['geometry'])
            triangles=shapely.get_parts(shapely.constrained_delaunay_triangles(poly))
            if not len(triangles): continue
            tree=STRtree(triangles); centers=shapely.get_coordinates(shapely.centroid(triangles))
            ids=[node(p,h,k) for p in centers]; sides={}
            for ti,t in enumerate(triangles):
                coords=list(t.exterior.coords)
                for b,c in zip(coords,coords[1:]):
                    key=tuple(sorted((b,c)))
                    if key in sides:
                        mid=node((np.array(b)+c)/2,h,k);edge(ids[ti],mid);edge(mid,sides[key])
                    else:sides[key]=ids[ti]
            def attach(p,j=None,oneway=False):
                p=np.asarray(p);t=int(tree.nearest(Point(p)))
                if triangles[t].distance(Point(p))>1e-6:return None
                if j is None:j=node(p,h,k)
                edge(j,ids[t],both=not oneway);return j
            for sid in joins[aid,pi]:
                s=sit[sid];p=s['xy']
                if sid not in seatnodes:seatnodes[sid]=node(p,h,k)
                if attach(p,seatnodes[sid],True) is not None:
                    choices.append((*edges[-1],len(aisle_names)-1))
            for i,end,p in portals[pi]:links[i,end]=attach(p)
            for ex in exitpolys[pi]:
                coords=base[off[k]:off[k+1]]*u
                found=np.flatnonzero(shapely.intersects_xy(ex.buffer(1.2*u) if ex.geom_type=='LineString' else ex,coords[:,0],coords[:,1]))
                # Distribute entries across the full concourse contact.
                for v in found[::max(1,len(found)//96)]:
                    j=attach(coords[v]);grid=int(off[k]+v)
                    if j is not None:edge(j,grid,both=False);exits.append(grid)
        for i,conn in enumerate(reg['transfers']):
            l,r=links.get((i,'a')),links.get((i,'b'))
            if l is None or r is None: continue
            chain=[l]
            for px,py,pz in profiles.get(conn['transfer_index'],[]):
                chain.append(node(np.array([px,py])*u,pz,aa[l-n]))
            chain.append(r)
            for v,w in zip(chain,chain[1:]):edge(v,w,1)
            source_transfers+=1
    print('Local exits:',len(seatnodes),'seat anchors;',source_transfers,'registered transfers;',len(exits),'concourse cells',flush=True)
    # At each evidence-supported end of a crossing, join a strip of actual footprint cells.
    from .ground_geometry import geo_xy, ground_profile
    hground=ground_profile(MODEL)
    external=json.loads((MODEL/'External-assembly.json').read_bytes())['surfaces']
    # Sample the existing outdoor profile, including its station threshold controls.
    # The 6 m interpolation lattice supplies elevations only; XY polygons stay intact.
    ground = np.flatnonzero(np.isin(areas,[v for key,v in owner.items() if key.startswith('flat:') and a['areas'][int(key[5:])]['profile']['kind']=='ground']))
    q=base[ground]/6; tile=np.floor(q).astype(int);frac=q-tile; values=np.zeros(len(q))
    lookup={}
    for dx,dy in ((0,0),(1,0),(0,1),(1,1)):
        keys,inv=np.unique(tile+[dx,dy],axis=0,return_inverse=True)
        for key in map(tuple,keys):
            if key not in lookup:lookup[key]=hground(np.asarray(key)*6*u)
        values+=np.asarray([lookup[tuple(k)] for k in keys])[inv]*(frac[:,0] if dx else 1-frac[:,0])*(frac[:,1] if dy else 1-frac[:,1])
    z[ground]=values
    bridges=[]
    for short,file,ends in [('1310038403','app-3d4d8fb50b24.json',('flat:1112','flat:1230')),('1310029418','app-c90093166aea.json',('flat:1112','flat:1112'))]:
        sid='external-ib5000:'+short;bk=owner[sid];foot=shape(next(s['geometry'] for s in external if s['id']==sid))
        route=json.loads((MODEL.parent/'routes'/file).read_bytes())[0]['paths'][0]
        line=LineString([geo_xy(*q) for q in route['points']['coordinates']])
        cross=[line.project(Point(q)) for seg in shapely.get_parts(line.intersection(foot)) if seg.length>0 for q in (seg.coords[0],seg.coords[-1])]
        bi=np.arange(off[bk],off[bk+1]); sampled=z[bi].copy()
        for distance,target in zip((min(cross),max(cross)),ends):
            p=np.asarray(line.interpolate(distance).coords[0])/u; k=owner[target]; fi=np.arange(off[k],off[k+1]);tree=cKDTree(base[fi])
            near=np.linalg.norm(base[bi]-p,axis=1); ind=np.flatnonzero(near<3)
            dst,j=tree.query(base[bi[ind]]); mask=dst<1.0
            b=bi[ind[mask]];f=fi[j[mask]]
            if not len(b):raise RuntimeError('No coincident landing cells: '+sid)
            floor_h=hground(p*u) if target=='flat:1112' else float(np.median(z[f]))
            # Full-width approach within the mapped bridge footprint. Height transition
            # length uses a 1:12 scenario grade, not an as-built ramp specification.
            delta=floor_h-float(np.median(sampled[ind[mask]]));length=max(4.,12*abs(delta))
            z[bi]+=delta*np.clip(1-near/length,0,1)
            for x,y in zip(b,f):edge(int(x),int(y),2)
            bridges.append(dict(bridge=sid,app=file,target=target,cells=len(b),bridge_node=int(b[0]),landing_node=int(f[0]),approach_length_m=length,landing_elevation_m=floor_h,profile='inferred on original bridge footprint'))
    xy=np.vstack((base,xx)); heights=np.r_[z,zz];area_ids=np.r_[areas,aa]
    from .floor_seams import calibrated_graph
    cooked=calibrated_graph(g,a,base,z,MODEL,CACHE) if not choice_edges else np.load(CACHE/'registered-edges.npz')
    src=np.repeat(np.arange(n,dtype=np.int32),np.diff(cooked['ptr']));dst=cooked['idx'];cost=cooked['cost']
    ex=np.asarray(edges,dtype=np.int32);ei,ej=ex.T;typ=np.asarray(tags)
    length=np.linalg.norm(xy[ei]-xy[ej],axis=1)
    dz=heights[ei]-heights[ej];dz[typ==2]=0 # landing heights already reconciled
    ec=np.maximum(.01,np.hypot(length,dz)/np.where(typ==1,.75,1.25))
    if choice_edges:
        stored=np.load(CACHE/'walk.npz')
        if not np.array_equal(stored['xy'],xy.astype('f4')) or not np.array_equal(stored['anchors'],list(seatnodes.values())):
            raise RuntimeError('Choice edges do not match the registered walk graph')
    np.savez(CACHE/'choice-edges.npz',seat=np.array(choices,dtype=np.int32),
             bridges=ex[typ==2],bridge_cost=ec[typ==2],aisle_names=aisle_names)
    if choice_edges:
        return
    src=np.r_[src,ei];dst=np.r_[dst,ej];cost=np.r_[cost,ec].astype(np.float32)
    # Coalescing by min prevents duplicate links from adding travel times.
    order=np.lexsort((cost,dst,src));src,dst,cost=src[order],dst[order],cost[order]
    keep=np.r_[True,(src[1:]!=src[:-1])|(dst[1:]!=dst[:-1])]
    G=csr_matrix((cost[keep],(src[keep],dst[keep])),shape=(len(xy),len(xy)));GT=G.T.tocsr()
    origin={o['id']:o for o in a['origins']}; sources=[];fields=[];parents=[];sinks=[]
    for name,_ in ENDPOINTS:
        if name in ORIGIN_KEY:
            o=origin[ORIGIN_KEY[name]];k=area(o['body_node']);ids=np.arange(off[k],off[k+1]);p=np.asarray(o['source_point_xy'])/u
            if 'spawn_region' in o:
                poly=shape(o['spawn_region']).buffer(-.28*u)
                ids=ids[shapely.intersects_xy(poly,base[ids,0]*u,base[ids,1]*u)]
            else:ids=ids[np.linalg.norm(base[ids]-p,axis=1)<2.]
        else:
            p=np.array(EXTRA[name]);anchor=np.argmin(np.linalg.norm(base-p,axis=1));k=areas[anchor]
            ids=np.arange(off[k],off[k+1]);ids=ids[np.linalg.norm(base[ids]-p,axis=1)<2.]
        if not len(ids):raise RuntimeError(name+' missing sink')
        d,pr,_=dijkstra(GT,indices=ids,min_only=True,return_predecessors=True)
        fields.append(d.astype('f4'));parents.append(pr);sinks.append(ids);sources.append(ids[0])
    # Directed local proof stops at the concourse; outside detours cannot help.
    from scipy.sparse.csgraph import breadth_first_order
    roots=np.unique(exits); subset=np.r_[roots,np.arange(n,len(xy))]
    localG=GT[subset][:,subset]; dist=dijkstra(localG,indices=np.arange(len(roots)),min_only=True)
    seat_ids=list(seatnodes);anchors=np.array([seatnodes[s] for s in seat_ids])
    ok=np.isfinite(dist[len(roots)+anchors-n])
    allb=[s for s in sit if not s.startswith('FLOOR-')]
    missing=sorted(set(allb)-{s for s,v in zip(seat_ids,ok) if v})
    for row in bridges:
        dest=1 if row['bridge'].endswith('8403') else 0
        row['can_reach_station']=bool(np.isfinite(fields[dest][row['bridge_node']]))
    validseats={s for s,v in zip(seat_ids,ok) if v}
    floors={s for s in sit if s.startswith('FLOOR-')}
    report=dict(seats=len(allb),verified_local=len(allb)-len(missing),missing=missing, floor_seats=len(floors),floor_gate_connections=len(floors&validseats),bridges=bridges,local_transfers=source_transfers)
    (OUT/'repair-evidence.json').write_text(json.dumps(report,indent=2))
    print('proof',len(allb)-len(missing),'/',len(allb),'missing',missing[:6],bridges,flush=True)
    np.savez(CACHE/'walk.npz',xy=xy.astype('f4'),z=heights.astype('f4'),areas=area_ids,seat_ids=seat_ids,anchors=anchors,base_count=n,sources=sources)
    np.save(CACHE/'successors.npy',np.asarray(parents))
    np.save(CACHE/'remaining-time.npy',np.asarray(fields))
if __name__=='__main__':
    import sys
    main('--choice-edges' in sys.argv)
