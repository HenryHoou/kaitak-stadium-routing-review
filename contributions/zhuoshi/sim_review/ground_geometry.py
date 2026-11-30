import json
import math
import numpy as np
from scipy.spatial import cKDTree
from shapely.geometry import Point, Polygon, LineString, shape
from shapely.ops import unary_union, nearest_points
from shapely.strtree import STRtree
from .paths import MODEL

SOURCE = MODEL.parent / 'source'
REGISTRATION = [0.4256177940120068, 0.002089839487810453, 0.13117319251953988, 0.8692299776722605]
SCALE = 0.4256229246748016

def read(path):
    return json.loads(path.read_bytes())

def local(lon,lat):
    radius=6378137
    return (np.deg2rad(np.asarray(lat)-22.32221904513)*radius,
            -np.deg2rad(np.asarray(lon)-114.1973456487)*radius*math.cos(math.radians(22.32221904513)))


def geo_xy(lon,lat):
    n,w=local(lon,lat)
    a,b,x,y=REGISTRATION
    return a*n-b*w+x,b*n+a*w+y


def footprint(f):
    return unary_union([Polygon([f['vertices'][i] for i in face]) for face in f['faces']])


class HeightField:
    def __init__(self,record):
        self.r=record;self.xy=np.asarray(record['xy']);self.h=np.asarray(record['heights_m']);self.faces=np.asarray(record['faces'])
        self.tri=self.xy[self.faces];self.polys=[Polygon(t) for t in self.tri];self.tree=STRtree(self.polys);self.nearest=cKDTree(self.xy)
    def __call__(self,p):
        q=Point(p)
        for ix in self.tree.query(q):
            i=int(ix);t=self.tri[i];m=np.column_stack((t[0]-t[2],t[1]-t[2]))
            try:w=np.linalg.solve(m,np.asarray(p)-t[2])
            except np.linalg.LinAlgError:continue
            if min(w[0],w[1],1-w.sum())>=-1e-8:return float(w[0]*self.h[self.faces[i,0]]+w[1]*self.h[self.faces[i,1]]+(1-w.sum())*self.h[self.faces[i,2]])
        # A nearest point on the unchanged outline may round just outside
        # the triangle's bounding box. Interpolate that same boundary face;
        # selecting its nearest vertex instead created false height steps.
        i=int(self.tree.nearest(q))
        if self.polys[i].distance(q)<=1e-4:
            near=np.asarray(nearest_points(self.polys[i],q)[0].coords[0]);t=self.tri[i]
            w=np.linalg.solve(np.column_stack((t[0]-t[2],t[1]-t[2])),near-t[2])
            weights=np.clip(np.array([w[0],w[1],1-w.sum()]),0.,1.)
            return float(weights@self.h[self.faces[i]]/weights.sum())
        return float(self.h[self.nearest.query(p)[1]])


def ground_profile(assembly_dir=MODEL):
    d=read(assembly_dir/'Site-height-fields-constrained.json');gf=HeightField(d['fields'][0]);outline=shape(d['fields'][0]['original_xy_geometry'])
    xy=np.asarray(d['ground_xy']);hh=np.asarray(d['ground_heights_m']);tree=cKDTree(xy)
    config_path=assembly_dir/'Ground-height-interpolation.json'
    config=read(config_path) if config_path.exists() else None
    # Extend the inferred App floor heights continuously into surrounding
    # ground. A single nearest boundary can switch abruptly across a bay's
    # medial axis. All nearby original boundary faces contribute smoothly;
    # the source floor itself and every XY contour remain unchanged.
    if config is not None:
        edges=np.sort(np.concatenate([gf.faces[:,[0,1]],gf.faces[:,[1,2]],gf.faces[:,[2,0]]]),axis=1)
        edges,counts=np.unique(edges,axis=0,return_counts=True);edges=edges[counts==1]
        rings=outline.boundary
        edges=np.asarray([e for e in edges if rings.distance(Point(gf.xy[e].mean(axis=0)))<=1e-6],int)
        boundary_xy=gf.xy[edges];boundary_h=gf.h[edges]
        boundary_lines=[LineString(q) for q in boundary_xy];boundary_tree=STRtree(boundary_lines)
        def boundary_height(p,q,fallback):
            ids=boundary_tree.query(q.buffer(15*SCALE))
            if not len(ids):return fallback
            a=boundary_xy[ids,0];delta=boundary_xy[ids,1]-a
            along=np.clip(np.sum((p-a)*delta,axis=1)/np.maximum(np.sum(delta*delta,axis=1),1e-24),0.,1.)
            distance=np.linalg.norm(a+along[:,None]*delta-p,axis=1)/SCALE
            weights=np.maximum(0.,1-(distance/15)**2)**2/np.maximum(distance**2,1e-20)
            if not weights.sum():return fallback
            values=boundary_h[ids,0]+along*(boundary_h[ids,1]-boundary_h[ids,0])
            return float(weights@values/weights.sum())
    native=read(SOURCE/'Native-model.json');heights=read(assembly_dir/'Heights.json')['levels']
    anchor_ids={'eb544cbd5305e151','3a750e90d28ce412','992c9b4109bf9cae'}
    landings=[(footprint(f),heights[f['level_id']]['elevation_m']) for f in native['features'] if f['id'] in anchor_ids]
    def h(p):
        q=Point(p)
        if outline.covers(q):return gf(p)
        if config is None:
            # Reproduce archived scenarios exactly. The explicit new model
            # replaces this discontinuous six-neighbour interpolation.
            dist,ix=tree.query(p,k=6);w=1/np.maximum(.1*SCALE,dist)**2;value=float(w@hh[ix]/w.sum())
        else:
            distance=np.linalg.norm(xy-p,axis=1)/SCALE
            log_weight=-(distance/config['decay_radius_m'])**4-np.log(distance**2+config['softening_m']**2)
            w=np.exp(log_weight-log_weight.max());value=float(w@hh/w.sum())
        near=nearest_points(outline,q)[0];gap=q.distance(near)/SCALE
        if gap<15:
            edge_height=gf(np.array(near.coords[0]))
            if config is not None:edge_height=boundary_height(p,q,edge_height)
            t=gap/15;t=t*t*(3-2*t);value=(1-t)*edge_height+t*value
        for landing,level in landings:
            distance=landing.distance(q)/SCALE
            if distance>=12:continue
            t=min(1,distance/12);w=1-t*t*(3-2*t)
            # Preserve the original App ground field exactly at its boundary.
            # A nearby closed bus fence may separate two physical datums;
            # it must not drag the park's complete floor up or down.
            edge=min(1,gap/12);w*=edge*edge*(3-2*edge)
            value=w*level+(1-w)*value
        return value
    return h
