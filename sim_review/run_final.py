"""North-stage CPU flow on the exact seat approaches and reviewed station grid."""
import os
import json
import sqlite3
import time

import numpy as np
from numba import njit
from .final_build import CACHE, OUT, ENDPOINTS, RES
from .flow_model import group_index, separate
from PIL import Image, ImageDraw
from shapely.geometry import shape
from .final_build import MODEL
from .flow_model import DEMAND

from .route_choice import delay, seat_pick, station_fields
from .recording import Recording, relocation_events, source_hashes as replay_source_hashes
from . import row_passage, step_transfers

CELL_LIMIT = 2
HEIGHT_BAND = 1.5
LAT_MAX = RES / 2
K_LAT = 0.45
# The first two counters partition rejected physical transfers. A missing graph
# successor prevents a proposal altogether and is counted separately.
EDGE_END_CAPACITY, EDGE_INTERIOR_CAPACITY, MISSING_SUCCESSOR = range(3)
MOVEMENT_COUNT_NAMES = ("edge_end_capacity", "edge_interior_capacity", "missing_successor")


def movement_counts(counts):
    return {name: int(value) for name, value in zip(MOVEMENT_COUNT_NAMES, counts)}


def speed_in_bins(counts):
    """Commanded m/s for occupants of 1.5 m square density bins."""
    rho = counts / 2.25
    crowded = 1.25 * np.clip(1 - np.exp(-1.913 * (1 / rho - 1 / 5.4)), .35, 1.)
    return np.where(counts == 1, 1.25, crowded)


@njit(cache=True)
def measure_step(ids, done, clock, dt, speed, travel, totals):
    """Accumulate active person-time and actual path length after lateral separation."""
    for i in ids:
        elapsed = dt if np.isnan(done[i]) else min(dt, max(0., done[i] - clock))
        if elapsed == 0.:
            continue
        distance = travel[i]
        totals[0] += elapsed
        totals[1] += elapsed * speed[i]
        totals[2] += distance
        if distance < .10 * elapsed:
            totals[3] += elapsed
        totals[4] = max(totals[4], distance - elapsed * speed[i])


def speed_summary(totals, wait_seconds):
    seconds, budget, distance, slow, excess = map(float, totals)
    return dict(active_person_s=seconds, target_distance_budget_m=budget, walked_path_m=distance,
                mean_density_limited_target_m_s=budget/seconds if seconds else None,
                mean_realized_path_m_s=distance/seconds if seconds else None,
                step_path_speed_below_0_10_person_s=slow, max_step_budget_excess_m=excess,
                unused_route_time_person_s=dict(zip(MOVEMENT_COUNT_NAMES, map(float, wait_seconds))))


def occupancy_grid(xy, z):
    # Source surfaces have separate raster origins. Share physical space even
    # when two graph nodes or an interpolated transfer occupy the same place.
    low=np.floor([xy[:,0].min()/RES,xy[:,1].min()/RES,z.min()/HEIGHT_BAND]).astype('i8')-3
    high=np.ceil([xy[:,0].max()/RES,xy[:,1].max()/RES,z.max()/HEIGHT_BAND]).astype('i8')+3
    return np.zeros(tuple(high-low+1), dtype='u1'), low


@njit(cache=True)
def space(x, y, z, origin):
    return (int(np.floor(x/RES+.5))-origin[0], int(np.floor(y/RES+.5))-origin[1],
            int(np.floor(z/HEIGHT_BAND+.5))-origin[2])


@njit(cache=True)
def crossing(a, b, start, end, width, offset):
    if a==b:return np.inf,np.inf,0
    direction=1 if b>a else -1
    boundary=(a+offset+.5*direction)*width
    return (boundary-start)/(end-start), width/abs(end-start),direction


@njit(cache=True)
def first_full_cell(grid, origin, x, y, z, nx, ny, nz):
    """Check every physical cell entered by this step, including mid-edge cells."""
    a,b,c=space(x,y,z,origin)
    u,v,w=space(nx,ny,nz,origin)
    tx,sx,dx=crossing(a,u,x,nx,RES,origin[0])
    ty,sy,dy=crossing(b,v,y,ny,RES,origin[1])
    tz,sz,dz=crossing(c,w,z,nz,HEIGHT_BAND,origin[2])
    while a!=u or b!=v or c!=w:
        t=min(tx,ty,tz)
        if tx<=t+1e-12:
            a+=dx;tx=tx+sx if a!=u else np.inf
        if ty<=t+1e-12:
            b+=dy;ty=ty+sy if b!=v else np.inf
        if tz<=t+1e-12:
            c+=dz;tz=tz+sz if c!=w else np.inf
        if grid[a,b,c]>=CELL_LIMIT:return (a*grid.shape[1]+b)*grid.shape[2]+c
    return -1


@njit(cache=True)
def clear_segment(grid,origin,x,y,z,nx,ny,nz):
    return first_full_cell(grid,origin,x,y,z,nx,ny,nz)<0


@njit(cache=True)
def admit(ids, admitted, x,y,z, grid,origin, clock):
    for i in ids:
        k=space(x[i],y[i],z[i],origin)
        if grid[k]<CELL_LIMIT:
            grid[k]+=1
            admitted[i]=clock


@njit(cache=True)
def slide_on_floor(sel,x,y,height,ox,oy,adjust_x,adjust_y,xy,areas,cell,aim,grid,origin,travel=None):
    for at,i in enumerate(sel):
        c=cell[i];j=aim[i]
        if areas[c]!=areas[j]:continue
        dx=adjust_x[at];dy=adjust_y[at]
        if (ox[i]+dx)**2+(oy[i]+dy)**2>LAT_MAX**2:continue
        nx=x[i]+dx;ny=y[i]+dy
        in_c=max(abs(nx-xy[c,0]),abs(ny-xy[c,1]))<=RES/2
        in_j=max(abs(nx-xy[j,0]),abs(ny-xy[j,1]))<=RES/2
        if not (in_c or in_j):continue
        if not clear_segment(grid,origin,x[i],y[i],height[i],nx,ny,height[i]):continue
        old=space(x[i],y[i],height[i],origin);new=space(nx,ny,height[i],origin)
        if old!=new:
            grid[old]-=1;grid[new]+=1
        if travel is not None:
            travel[i]+=np.hypot(nx-x[i],ny-y[i])
        ox[i]+=nx-x[i];oy[i]+=ny-y[i]
        x[i]=nx;y[i]=ny


@njit(cache=True)
def one_boundary(a,b,x,y,z,nx,ny,nz,origin):
    """Split a swept step inside its first entered cell if it traverses several."""
    if a==b:return 1.
    tx,ix,_=crossing(a[0],b[0],x,nx,RES,origin[0])
    ty,iy,_=crossing(a[1],b[1],y,ny,RES,origin[1])
    tz,iz,_=crossing(a[2],b[2],z,nz,HEIGHT_BAND,origin[2])
    first=min(tx,ty,tz)
    if tx<=first+1e-12:tx=tx+ix if abs(b[0]-a[0])>1 else np.inf
    if ty<=first+1e-12:ty=ty+iy if abs(b[1]-a[1])>1 else np.inf
    if tz<=first+1e-12:tz=tz+iz if abs(b[2]-a[2])>1 else np.inf
    second=min(tx,ty,tz)
    return min(1.,(first+second)/2) if second<=1. else 1.


@njit(cache=True)
def on_edge_floor(x,y,c,j,xy):
    return min(max(abs(x-xy[c,0]),abs(y-xy[c,1])),
               max(abs(x-xy[j,0]),abs(y-xy[j,1])))<=RES/2+1e-7


@njit(cache=True)
def floor_link(a,b,ptr,idx,portal):
    for h in range(ptr[a],ptr[a+1]):
        if idx[h]==b and not portal[h]:return True
    return False


@njit(cache=True)
def registered_seconds(a, b, ptr, idx, cost):
    # Local seat links are outside the base CSR; their stored successor field
    # or their physical walking length supplies the runtime duration.
    if a + 1 < len(ptr):
        for h in range(ptr[a], ptr[a+1]):
            if idx[h] == b:
                return cost[h]
    return 0.


@njit(cache=True)
def open_floor_step(i,c,j,previous,e_field,xy,z,areas,ptr,idx,cost,portal,grid,origin,pitch_start,retrying):
    """Compare forward floor neighbours once per edge, using local room ahead."""
    if portal.size==0 or not floor_link(c,j,ptr,idx,portal):
        return j
    # Stable within a few metres: small individual preferences break grid ties
    # without sampling new noise each half-second or recomputing a global field.
    sector=int(np.floor(xy[c,0]/7))+733*int(np.floor(xy[c,1]/7))
    h=((i+1)*2654435761+sector*1664525)&0xffffffff
    h=((h^(h>>16))*2246822519)&0xffffffff
    bx=((h&255)/127.5-1)*.31;by=(((h>>8)&255)/127.5-1)*.31
    best=np.inf;chosen=j
    here=space(xy[c,0],xy[c,1],z[c],origin)
    for edge in range(ptr[c],ptr[c+1]):
        k=idx[edge]
        if portal[edge] or k==previous or e_field[k]>=e_field[c]:continue
        dx=xy[k,0]-xy[c,0];dy=xy[k,1]-xy[c,1]
        length=np.hypot(dx,dy)
        seam=areas[c]!=areas[k]
        if length<.001 or length>(2.401 if seam else .86):continue
        target=space(xy[k,0],xy[k,1],z[k],origin)
        if target!=here and grid[target]>=CELL_LIMIT:continue
        # New pitch links were checked against the polygon including holes.
        # For the older base raster, avoid taking a new unsupported corner cut.
        if k!=j and not seam and c<pitch_start and abs(dx)>.01 and abs(dy)>.01:
            sx=False;sy=False
            for at in range(ptr[c],ptr[c+1]):
                n=idx[at]
                if portal[at] or areas[n]!=areas[c]:continue
                sx|=abs(xy[n,0]-xy[k,0])<.001 and abs(xy[n,1]-xy[c,1])<.001
                sy|=abs(xy[n,1]-xy[k,1])<.001 and abs(xy[n,0]-xy[c,0])<.001
            if not (sx and sy):continue
        ux=dx/length;uy=dy/length
        crowd=0.
        for ahead_m in (.9,1.8,2.7):
            a,b,d=space(xy[c,0]+ux*ahead_m,xy[c,1]+uy*ahead_m,z[k],origin)
            if 0<=a<grid.shape[0] and 0<=b<grid.shape[1]:crowd+=grid[a,b,d]
        turn=0.
        if previous>=0:
            vx=xy[c,0]-xy[previous,0];vy=xy[c,1]-xy[previous,1]
            turn=-.12*(vx*ux+vy*uy)/max(.001,np.hypot(vx,vy))
        score=e_field[k]+cost[edge]+.20*crowd+.32*grid[target]+bx*ux+by*uy+turn
        if score >= best:
            continue
        # Ordinary transfers can use a cell vacated in the same round. Check
        # before committing to a one-way seam where retreat would be illegal.
        irreversible_span = seam and max(abs(target[0] - here[0]), abs(target[1] - here[1]),
                                         abs(target[2] - here[2])) > 1 and not floor_link(k,c,ptr,idx,portal)
        if (retrying or irreversible_span) and not clear_segment(
                grid, origin, xy[c,0], xy[c,1], z[c], xy[k,0], xy[k,1], z[k]):
            continue
        chosen = k
        best = score
    return chosen


@njit(cache=True)
def retreat_option(i,c,j,previous,fraction,x,y,height,speed,budget,field,xy,z,areas,
                   ptr,idx,cost,portal,grid,origin,base_n,pitch_start):
    """Find a legal detour after a failed transfer while still in the start cell."""
    if not (0 < fraction < 1 and c < base_n and j < base_n and areas[c] != areas[j]):
        return j, 0.
    here = space(xy[c,0],xy[c,1],z[c],origin)
    if space(x,y,height,origin) != here:
        return j, 0.
    target = space(xy[j,0],xy[j,1],z[j],origin)
    if max(abs(target[0]-here[0]),abs(target[1]-here[1]),abs(target[2]-here[2])) <= 1:
        return j, 0.
    if not floor_link(c,j,ptr,idx,portal) or not floor_link(j,c,ptr,idx,portal):
        return j, 0.
    dx = x - xy[c,0]; dy = y - xy[c,1]; dz = height - z[c]
    if max(abs(dx-fraction*(xy[j,0]-xy[c,0])), abs(dy-fraction*(xy[j,1]-xy[c,1])),
           abs(dz-fraction*(z[j]-z[c]))) > 1e-6:
        return j, 0.
    distance = np.sqrt(dx*dx + dy*dy + dz*dz)
    reverse_time = max(distance / max(speed, 1e-12), fraction * registered_seconds(j,c,ptr,idx,cost))
    if distance <= 0 or reverse_time > budget + 1e-10:
        return j, 0.
    alternative = open_floor_step(i,c,j,previous,field,xy,z,areas,ptr,idx,cost,portal,
                                  grid,origin,pitch_start,True)
    return alternative, distance


@njit(cache=True)
def local_heading(c,j,px,py,pz,previous,was_waiting,xy,z,areas,ptr,idx,portal,
                  field,parent,grid,origin,base_n):
    """Reconsider the next floor cell from the walker's committed position."""
    if j<0 or c>=base_n or j>=base_n or areas[c]!=areas[j]:return c,j
    here=space(px,py,pz,origin)
    dest=space(xy[j,0],xy[j,1],z[j],origin)
    if dest==here:return c,j
    used=grid[dest]
    if used==0 and not was_waiting:return c,j
    if not floor_link(c,j,ptr,idx,portal):return c,j
    # Anchor to the cell that contains the actual position. Preserve cross-floor
    # transfers and never cut diagonally across a hole or a missing corner.
    u=c
    if max(abs(px-xy[c,0]),abs(py-xy[c,1]))>RES/2+1e-6:
        u=-1
        for h in range(ptr[c],ptr[c+1]):
            k=idx[h]
            if not portal[h] and areas[k]==areas[c] and max(abs(px-xy[k,0]),abs(py-xy[k,1]))<=RES/2+1e-6:
                u=k;break
        if u<0 or u==j or field[u]==0:return c,j
    goal=parent[u]
    if goal<0:return c,j
    best=field[j]+np.hypot(xy[j,0]-px,xy[j,1]-py)/1.25+.45*used-.10
    if used>=CELL_LIMIT or (was_waiting and not clear_segment(grid,origin,px,py,pz,xy[j,0],xy[j,1],z[j])):
        best=np.inf
    selected=j
    for h in range(ptr[u],ptr[u+1]):
        k=idx[h]
        if portal[h] or areas[k]!=areas[u] or k==previous or k==j:continue
        if not np.isfinite(field[k]) or field[k]>field[u]+.5:continue
        dx=xy[k,0]-xy[u,0];dy=xy[k,1]-xy[u,1]
        if max(abs(dx),abs(dy))>RES+.0001:continue
        key=space(xy[k,0],xy[k,1],z[k],origin)
        if key==here or grid[key]>=CELL_LIMIT:continue
        if abs(dx)>.01 and abs(dy)>.01:
            has_x=False;has_y=False
            for edge in range(ptr[u],ptr[u+1]):
                n=idx[edge]
                if portal[edge] or areas[n]!=areas[u]:continue
                if abs(xy[n,0]-xy[k,0])<.001 and abs(xy[n,1]-xy[u,1])<.001:has_x=True
                if abs(xy[n,0]-xy[u,0])<.001 and abs(xy[n,1]-xy[k,1])<.001:has_y=True
            if not (has_x and has_y):continue
        score=field[k]+np.hypot(xy[k,0]-px,xy[k,1]-py)/1.25+.45*grid[key]
        if score<best and clear_segment(grid,origin,px,py,pz,xy[k,0],xy[k,1],z[k]):
            selected=k;best=score
    if selected==j:return c,j
    return u,selected


DETOUR_WAIT_S = 5.
DETOUR_RETRY_S = 20.
DETOUR_STEPS = 12
DETOUR_NODES = 64


def detour_state(people):
    # Row: remaining count, followed by the route in reverse order (including its start).
    return np.zeros((people, DETOUR_STEPS+2), "i4"), np.zeros(people), np.zeros(1, "i8")


@njit(cache=True)
def plan_floor_detour(start, blocked_node, field, xy, z, areas, ptr, idx, portal, grid, origin, route):
    """Find a directed ordinary-floor path past the occupied next cell."""
    nodes = np.empty(DETOUR_NODES, np.int32)
    parents = np.empty(DETOUR_NODES, np.int32)
    depths = np.empty(DETOUR_NODES, np.int32)
    nodes[0], parents[0], depths[0] = start, -1, 0
    seen = {start}
    head, size = 0, 1
    while head < size:
        node = nodes[head]
        if depths[head] < DETOUR_STEPS:
            for h in range(ptr[node], ptr[node+1]):
                k = idx[h]
                if portal[h] or k in seen or k == blocked_node or areas[k] != areas[start]:
                    continue
                if not np.isfinite(field[k]):
                    continue
                dx, dy = xy[k,0]-xy[node,0], xy[k,1]-xy[node,1]
                if dx*dx+dy*dy > (.86)**2:
                    continue
                if not clear_segment(grid,origin,xy[node,0],xy[node,1],z[node],xy[k,0],xy[k,1],z[k]):
                    continue
                seen.add(k)
                # Lower cost than the blocked node prevents immediately
                # sending this walker back through it on the static route.
                if field[k] < min(field[start],field[blocked_node]) or field[k] == 0:
                    route[0], route[1] = depths[head]+1, k
                    at, pos = head, 2
                    while at >= 0:
                        route[pos] = nodes[at]
                        pos += 1
                        at = parents[at]
                    return True
                if size < DETOUR_NODES:
                    nodes[size], parents[size], depths[size] = k, head, depths[head]+1
                    size += 1
        head += 1
    return False


@njit(cache=True)
def advance(ids,cell,frac,aim,ep,speed,xy,z,field,parent,ptr,idx,cost,portal,occ,dt,
            x,y,height,done,release,clock,bridge_area,areas,visits,base_n,local_exit,
            adaptive, branch_field,branch_parent,approaches,mode,station_pick,choice_time,quiet_pick,
            preference,bucket,count,start_cell,seat_row,seat_ptr,target,aisle,seat_stats,
            ox,oy,grid,origin,previous,waiting,events,lanes=None,wide=None,blocked=None,travel=None,wait_since=None,steer=False,pitch_start=-1,reason_counts=None,wait_seconds=None,detours=None,dynamic_routing=False,notice_routes=None):
    active=ids.copy()
    budgets=np.full(len(cell),dt)
    flat=grid.reshape(-1)
    while len(active):
        src=np.empty(len(active),np.int64);dst=src.copy()
        proposal=np.empty((len(active),5))
        at_edge_end=np.empty(len(active),np.bool_)
        following=np.empty_like(active)
        for at,i in enumerate(active):
            if blocked is not None:blocked[i]=-1
            budget=budgets[i]
            a=space(x[i],y[i],height[i],origin)
            src[at]=(a[0]*grid.shape[1]+a[1])*grid.shape[2]+a[2]
            dst[at]=src[at]
            proposal[at,4]=-1.
            c=cell[i]; e=ep[i]
            r=mode[i]
            if adaptive and not dynamic_routing and r<0 and e<2 and aim[i]<0 and c<base_n and approaches[e,c]:
                free=branch_field[2*e+1,c]-branch_field[2*e,c]+preference[i]
                quiet_pick[i]=int(free<0)
                via_delay=delay(c,branch_field[2*e+1],branch_parent[2*e+1],bucket,count,30.)
                bypass_delay=delay(c,branch_field[2*e],branch_parent[2*e],bucket,count,30.)
                station_pick[i]=int(free+via_delay-bypass_delay<0)
                choice_time[i]=clock+dt-budget
                r=2*e+station_pick[i];mode[i]=r
            active_field=field[e] if r<0 else branch_field[r]
            active_parent=parent[e] if r<0 else branch_parent[r]
            if notice_routes is not None and c>=pitch_start and notice_routes[0][i]>=0:
                gate=notice_routes[0][i]
                active_field=notice_routes[1][gate]
                active_parent=notice_routes[2][gate]
            f=active_field[c]
            if f==0:
                grid[space(x[i],y[i],height[i],origin)]-=1
                done[i]=clock+dt-budget; continue
            j=aim[i]
            if j<0:
                j=active_parent[c]
                if j<0:
                    if reason_counts is not None: reason_counts[MISSING_SUCCESSOR]+=1
                    if wait_seconds is not None: wait_seconds[MISSING_SUCCESSOR]+=budget
                    continue
                if adaptive and c==start_cell[i] and seat_row[i]>=0:
                    j,quiet=seat_pick(i,c,e,seat_row,seat_ptr,target,aisle,field,parent,xy,z,bucket,count)
                    seat_stats[i,0]=j;seat_stats[i,1]=quiet
                here=space(x[i],y[i],height[i],origin)
                target_space=space(xy[j,0],xy[j,1],z[j],origin)
                load=grid[target_space]-(target_space==here)
                distributed=pitch_start>=0 and (c<base_n or c>=pitch_start)
                if distributed:
                    alt=open_floor_step(i,c,j,previous[i],active_field,xy,z,areas,ptr,idx,cost,portal,grid,origin,pitch_start,waiting[i])
                    if alt!=j:events[5]+=1
                    j=alt
                if c<base_n and load>0 and (not distributed or j==active_parent[c]):
                    # Try real same-surface edges, including a short level
                    # sidestep. Keep a valid preferred portal when it has room.
                    best=f+.25*load if load<CELL_LIMIT else np.inf
                    gx=xy[j,0]-xy[c,0];gy=xy[j,1]-xy[c,1]
                    for h in range(ptr[c],ptr[c+1]):
                        k=idx[h]
                        if portal[h] or areas[c]!=areas[k] or k==previous[i]:continue
                        fk=active_field[k]
                        if not np.isfinite(fk) or fk>f+.8:continue
                        dx=xy[k,0]-xy[c,0];dy=xy[k,1]-xy[c,1]
                        if dx*gx+dy*gy < -1e-5:continue
                        candidate=space(xy[k,0],xy[k,1],z[k],origin)
                        used=grid[candidate]-(candidate==here)
                        if used>=CELL_LIMIT:continue
                        score=fk+cost[h]+.25*used
                        if score<best and clear_segment(grid,origin,x[i],y[i],height[i],xy[k,0],xy[k,1],z[k]):
                            best=score;j=k
                aim[i]=j
            on_detour = False
            if detours is not None and steer and r<0 and (c<base_n or (pitch_start>=0 and c>=pitch_start)):
                routes,retry_after,started=detours
                route=routes[i]
                count_left=route[0]
                if count_left and route[count_left]==c:
                    count_left-=1
                    route[0]=count_left
                if count_left:
                    next_node=route[count_left]
                    if route[count_left+1]!=c or (frac[i]>0 and j!=next_node):
                        route[0]=0
                    elif frac[i]==0 and not clear_segment(grid,origin,x[i],y[i],height[i],xy[next_node,0],xy[next_node,1],z[next_node]):
                        route[0]=0
                    else:
                        j=next_node; aim[i]=j; on_detour=True
            if steer and not on_detour and budget==dt and c<base_n and (pitch_start<0 or waiting[i]):
                u,k=local_heading(c,j,x[i],y[i],height[i],previous[i],waiting[i],xy,z,areas,ptr,idx,
                                  portal,active_field,active_parent,grid,origin,base_n)
                if k!=j:
                    if frac[i]>0:events[6]+=1
                    events[5]+=1
                    c=u;j=k;cell[i]=u;aim[i]=k;f=active_field[u]
                    dx=xy[k,0]-xy[u,0];dy=xy[k,1]-xy[u,1]
                    frac[i]=max(0.,min(.999999,((x[i]-xy[u,0])*dx+(y[i]-xy[u,1])*dy)/max(1e-12,dx*dx+dy*dy)))
                    ox[i]=x[i]-xy[u,0]-frac[i]*dx
                    oy[i]=y[i]-xy[u,1]-frac[i]*dy
            if (detours is not None and steer and not on_detour and r<0 and wait_since is not None
                    and waiting[i] and clock-wait_since[i]>=DETOUR_WAIT_S
                    and clock>=detours[1][i] and (c<base_n or (pitch_start>=0 and c>=pitch_start))):
                detours[1][i]=clock+DETOUR_RETRY_S
                target_box=space(xy[j,0],xy[j,1],z[j],origin)
                if (target_box!=a and grid[target_box]>=CELL_LIMIT and areas[c]==areas[j]
                        and a==space(xy[c,0],xy[c,1],z[c],origin) and floor_link(c,j,ptr,idx,portal)):
                    rx,ry,rz=x[i]-xy[c,0],y[i]-xy[c,1],height[i]-z[c]
                    distance=np.sqrt(rx*rx+ry*ry+rz*rz)
                    duration=0.
                    if distance>1e-9:
                        aligned=max(abs(rx-frac[i]*(xy[j,0]-xy[c,0])),abs(ry-frac[i]*(xy[j,1]-xy[c,1])),
                                    abs(rz-frac[i]*(z[j]-z[c])))<1e-6
                        if not aligned or not floor_link(j,c,ptr,idx,portal):
                            duration=np.inf
                        else:
                            duration=max(distance/speed[i],frac[i]*registered_seconds(j,c,ptr,idx,cost))
                    if duration<=budget and plan_floor_detour(
                            c,j,active_field,xy,z,areas,ptr,idx,portal,grid,origin,detours[0][i]):
                        # Retrace only on the same registered, reversible edge,
                        # entirely within this occupied cell and this time budget.
                        budgets[i]-=duration; budget=budgets[i]
                        x[i]=xy[c,0];y[i]=xy[c,1];height[i]=z[c]
                        ox[i]=0.;oy[i]=0.;frac[i]=0.
                        if travel is not None:travel[i]+=distance
                        route=detours[0][i]
                        j=route[route[0]]
                        aim[i]=j
                        detours[2][0]+=1
            cx,cy=xy[c,0],xy[c,1]; jx,jy=xy[j,0],xy[j,1]
            if c>=base_n and lanes is not None and wide is not None and (pitch_start<0 or (c<pitch_start and j<pitch_start)):
                cx,cy=row_passage.shifted(c,lanes[i],wide,xy)
                jx,jy=row_passage.shifted(j,lanes[i],wide,xy)
            dx=jx-cx; dy=jy-cy
            length=(dx*dx+dy*dy+(z[j]-z[c])**2)**.5
            duration=max(.008,length/max(speed[i],.04))
            crossed=r>=0 and r%2==1 and areas[c]==bridge_area[e] and areas[j]!=bridge_area[e]
            next_f=branch_field[r-1,j] if crossed else active_field[j]
            if not dynamic_routing and j==active_parent[c]:
                duration=max(duration,f-next_f)
            else:
                # A difference of destination costs gives the edge time only
                # on a static shortest-path successor. Detours and dynamic
                # congestion fields always use the registered physical duration.
                duration=max(duration,registered_seconds(c,j,ptr,idx,cost))
            remaining=1-frac[i]
            distance_left=((jx-x[i])**2+(jy-y[i])**2+(z[j]-height[i])**2)**.5
            time_left=max(duration*remaining,distance_left/max(speed[i],.04))
            take=min(budget,time_left)
            ratio=min(1.,take/time_left)
            # Walk from the committed position. Existing lateral displacement
            # decays toward the end of this edge without jumping at a turn.
            vx=(jx-x[i])*ratio;vy=(jy-y[i])*ratio;vz=(z[j]-height[i])*ratio
            if c<base_n and areas[c]==areas[j] and length>1e-9 and (dx==0 or dy==0):
                # The union of these two face-adjacent floor cells is convex.
                # Diagonal base detours still use their registered graph edges.
                ux=dx/length;uy=dy/length
                side=0.; weight=0.
                for h in range(ptr[c],ptr[c+1]):
                    k=idx[h]
                    if portal[h] or areas[k]!=areas[c] or occ[k]==0:continue
                    side+=occ[k]*((xy[k,0]-xy[c,0])*(-uy)+(xy[k,1]-xy[c,1])*ux)
                    weight+=occ[k]
                if weight and max(abs(dx),abs(dy))<=RES+1e-4:
                    displacement=-side/weight*K_LAT*speed[i]*take*(1-ratio)
                    sx=vx-uy*displacement;sy=vy+ux*displacement
                    nf=frac[i]+remaining*ratio
                    if (x[i]+sx-cx-nf*dx)**2+(y[i]+sy-cy-nf*dy)**2<=LAT_MAX**2 and on_edge_floor(x[i]+sx,y[i]+sy,c,j,xy):
                        vx=sx;vy=sy
            scale=min(1.,speed[i]*take/max(1e-20,(vx*vx+vy*vy+vz*vz)**.5))
            vx*=scale;vy*=scale;vz*=scale
            nx=x[i]+vx;ny=y[i]+vy;nz=height[i]+vz
            b=space(nx,ny,nz,origin)
            piece=one_boundary(a,b,x[i],y[i],height[i],nx,ny,nz,origin)
            nx=x[i]+piece*vx;ny=y[i]+piece*vy;nz=height[i]+piece*vz
            b=space(nx,ny,nz,origin)
            dst[at]=(b[0]*grid.shape[1]+b[1])*grid.shape[2]+b[2]
            if (reason_counts is not None or wait_seconds is not None) and a!=b:
                at_edge_end[at]=b==space(jx,jy,z[j],origin)
            proposal[at,0]=nx;proposal[at,1]=ny;proposal[at,2]=nz
            proposal[at,3]=frac[i]+remaining*ratio*scale*piece
            proposal[at,4]=take*piece

        accepted=step_transfers.settle(src,dst,flat,CELL_LIMIT)
        nfollow=0
        for at,i in enumerate(active):
            take=proposal[at,4]
            if take<0:continue
            if not accepted[at]:
                if reason_counts is not None:
                    index=EDGE_END_CAPACITY if at_edge_end[at] else EDGE_INTERIOR_CAPACITY
                    reason_counts[index]+=1
                if wait_since is not None and not np.isfinite(wait_since[i]):
                    wait_since[i]=clock+dt-budgets[i]
                if blocked is not None:blocked[i]=dst[at]
                if frac[i]==0:aim[i]=-1
                waiting[i]=True;events[0]+=1
                if steer and pitch_start>=0 and frac[i]>0:
                    c=cell[i]; j=aim[i]; r=mode[i]
                    active_field=field[ep[i]] if r<0 else branch_field[r]
                    if notice_routes is not None and c>=pitch_start and notice_routes[0][i]>=0:
                        active_field=notice_routes[1][notice_routes[0][i]]
                    alternative, distance = retreat_option(
                        i,c,j,previous[i],frac[i],x[i],y[i],height[i],speed[i],budgets[i],
                        active_field,xy,z,areas,ptr,idx,cost,portal,grid,origin,base_n,pitch_start)
                    if alternative != j:
                        # Retrace the already walked segment. Both endpoints are
                        # in the same (convex) occupancy cell, so its count holds.
                        reverse_time=max(distance/speed[i], frac[i]*registered_seconds(j,c,ptr,idx,cost))
                        x[i]=xy[c,0]; y[i]=xy[c,1]; height[i]=z[c]
                        frac[i]=0.; ox[i]=0.; oy[i]=0.; aim[i]=alternative
                        if travel is not None: travel[i]+=distance
                        budgets[i]-=reverse_time
                        events[5]+=1; events[6]+=1
                        if budgets[i]>1e-7:
                            following[nfollow]=i;nfollow+=1
                        continue
                if wait_seconds is not None:
                    index=EDGE_END_CAPACITY if at_edge_end[at] else EDGE_INTERIOR_CAPACITY
                    wait_seconds[index]+=budgets[i]
                continue
            if wait_since is not None and src[at]!=dst[at]:wait_since[i]=np.inf
            c=cell[i];j=aim[i];e=ep[i];r=mode[i]
            active_parent=parent[e] if r<0 else branch_parent[r]
            active_field=field[e] if r<0 else branch_field[r]
            if notice_routes is not None and c>=pitch_start and notice_routes[0][i]>=0:
                gate=notice_routes[0][i]
                active_field=notice_routes[1][gate]
                active_parent=notice_routes[2][gate]
            crossed=r>=0 and r%2==1 and areas[c]==bridge_area[e] and areas[j]!=bridge_area[e]
            next_f=branch_field[r-1,j] if crossed else active_field[j]
            nx,ny,nz,fraction=proposal[at,:4]
            dx=xy[j,0]-xy[c,0];dy=xy[j,1]-xy[c,1]
            offset_x=nx-xy[c,0]-fraction*dx
            offset_y=ny-xy[c,1]-fraction*dy
            if travel is not None:
                travel[i]+=((x[i]-nx)**2+(y[i]-ny)**2+(height[i]-nz)**2)**.5
            if src[at]!=dst[at] and c>=base_n and lanes is not None and wide is not None and (pitch_start<0 or (c<pitch_start and j<pitch_start)) and lanes[i] and (wide[c] or wide[j]):
                events[4]+=1
            if waiting[i] and (x[i]!=nx or y[i]!=ny or height[i]!=nz):
                waiting[i]=False;events[1]+=1
            x[i]=nx;y[i]=ny;height[i]=nz;ox[i]=offset_x;oy[i]=offset_y
            frac[i]=fraction;budgets[i]-=take;budget=budgets[i]
            if frac[i]<1.-1e-10:
                if budget>1e-7:
                    following[nfollow]=i;nfollow+=1
                continue
            if c>=base_n and j<base_n:local_exit[i]=clock+dt-budget
            if notice_routes is not None and c>=pitch_start and j<base_n:
                notice_routes[4][i]=notice_routes[3][j]
            for b in range(2):
                if areas[c]!=bridge_area[b] and areas[j]==bridge_area[b]:
                    visits[i,b]+=1
            if c<base_n and areas[c]==areas[j] and j!=active_parent[c]:
                k=active_parent[c]
                dot=dx*(xy[k,0]-xy[c,0])+dy*(xy[k,1]-xy[c,1])
                if abs(dot)<1e-5:events[2]+=1
                if abs(dx)>1e-5 and abs(dy)>1e-5:events[3]+=1
            previous[i]=c;cell[i]=j;frac[i]=0.;aim[i]=-1
            if crossed:mode[i]=r-1
            if next_f==0:
                flat[dst[at]]-=1
                done[i]=clock+dt-budget
            elif budget>1e-7:
                following[nfollow]=i;nfollow+=1
        active=following[:nfollow]

def transport_outcome(arrival_times, unreachable=0):
    """Use the whole initial population as the denominator for both milestones."""
    observed = np.sort(arrival_times[np.isfinite(arrival_times)])
    population = len(arrival_times)
    threshold = (9 * population + 9) // 10
    completed = len(observed) == population
    return dict(
        arrived=len(observed),
        completed=completed,
        stop_reason=('all_arrived' if completed else 'all_reachable_arrived'
                     if len(observed) + unreachable == population else 'time_limit'),
        t90_s=float(observed[threshold - 1]) if threshold and len(observed) >= threshold else None,
        t100_s=float(observed[-1]) if population and completed else None,
    )


def main(adaptive=False,quick_seconds=0,metered=False,steer=False,assisted=False,record_assisted=False,
         relocation_enabled=True, departure='waves', dynamic_routing=False, crowd_app=None):
    from pathlib import Path
    from hashlib import sha256
    from .destinations import CERTIFICATE
    registration = CACHE / CERTIFICATE
    graph_digest = sha256(registration.read_bytes()).hexdigest() if registration.is_file() else None
    source_hashes = replay_source_hashes()
    routing_policy = 'dynamic' if dynamic_routing else 'static'
    notice_spec={}
    notices=None
    if crowd_app is not None:
        if crowd_app not in ('on','off') or dynamic_routing or relocation_enabled or not record_assisted:
            raise ValueError('The crowd-app pair uses recorded static routing with relocation off.')
        from . import app_guidance
        source_hashes['app_guidance.py']=sha256(Path(app_guidance.__file__).read_bytes()).hexdigest()
        notice_spec=dict(crowd_app=crowd_app, eligible_scope='concert-floor spectators', notice_seed=app_guidance.SEED,
                         uptake_probability=app_guidance.UPTAKE, signal_interval_s=app_guidance.INTERVAL_S)
    if dynamic_routing:
        from . import dynamic_routing as dyn
        source_hashes['dynamic_routing.py'] = sha256(Path(dyn.__file__).read_bytes()).hexdigest()
    for module in (row_passage, step_transfers):
        path = Path(module.__file__)
        source_hashes[path.name] = sha256(path.read_bytes()).hexdigest()
    start=time.perf_counter();w=np.load(CACHE/'walk.npz');g=np.load(CACHE/'graph.npz')
    with np.load(CACHE/'registered-edges.npz') as registered:
        g={key:(registered[key] if key in registered.files else g[key]) for key in g.files}
    field=np.load(CACHE/'remaining-time.npy',mmap_mode='r');parent=np.load(CACHE/'successors.npy',mmap_mode='r')
    xy=w['xy'];z=w['z'];areas=w['areas'];base_n=int(w['base_count'])
    seats=dict(zip(w['seat_ids'],w['anchors']))
    with sqlite3.connect(DEMAND.as_uri()+'?mode=ro',uri=True) as con:
        people=[json.loads(r[0]) for r in con.execute('select info from people order by rowid')]
    m=len(people);cell=np.array([seats[p['seat_id']] for p in people],dtype=np.int32)
    rng=np.random.default_rng(7)
    if departure != 'waves' and not assisted:
        raise ValueError('Departure policy selection requires the full recorded scenario.')
    if assisted:
        from . import assisted_wave
        if not (metered and steer and quick_seconds):raise ValueError('Assisted waves require the metered steering trial')
        rel,departure_spec=assisted_wave.departure_scenario(people,departure)
        relocations=[]
        source_hashes['assisted_wave.py']=sha256(Path(assisted_wave.__file__).read_bytes()).hexdigest()
    else:
        rel=np.array([float(p.get('release_s',0)) for p in people])
    ep=rng.choice(len(ENDPOINTS),m,p=[s for _,s in ENDPOINTS]).astype('i4')
    reachable=np.isfinite(field[ep,cell]);x,y=xy[cell].T.astype('f8');height=z[cell].astype('f8')
    done=np.full(m,np.nan);local_exit=done.copy();frac=np.zeros(m);aim=np.full(m,-1,np.int32)
    speed=np.zeros(m,np.float32);visits=np.zeros((m,2),np.int32)
    ptr,idx,cost,portal=(g[k] for k in ('ptr','idx','cost','portal'))
    bridge=np.array([g['surf_id'].tolist().index('external-ib5000:'+i) for i in ['1310029418','1310038403']])
    shots={};tracks=[];track_t=[];ox=np.zeros(m);oy=np.zeros(m)
    grid,origin=occupancy_grid(xy,z)
    previous=np.full(m,-1,'i4');waiting=np.zeros(m,bool);events=np.zeros(7,'i8')
    reason_counts=np.zeros(len(MOVEMENT_COUNT_NAMES),'i8')
    admitted=np.full(m,np.inf);order_rng=np.random.default_rng(91)
    measured_peak=0;checked_steps=0;nonempty_steps=0
    density_peak=0;frames_summary=[]
    sample=np.arange(0,m,75);occ=np.zeros(len(xy),np.int32);last=np.empty(0,np.int32)
    dest=(OUT/'simultaneous-quick' if quick_seconds else OUT/'adaptive' if adaptive else OUT)
    if metered:
        if not quick_seconds or not adaptive:raise ValueError('Metered trial requires --adaptive and --quick-seconds')
        dest=OUT/'metered-exits'
    if steer:
        if not quick_seconds:raise ValueError('Local steering trial requires --quick-seconds')
        dest=dest/'local-steering'
    if assisted:
        mode_name = 'connected-recovery' if relocation_enabled else 'without-relocation'
        if departure != 'waves':
            mode_name += '-' + departure
        if dynamic_routing:
            mode_name += '-dynamic'
        if crowd_app is not None:
            mode_name += '-app-'+crowd_app
        dest=dest/'assisted-waves'/mode_name
    elif dynamic_routing:
        dest=dest/'dynamic'
    if record_assisted:
        if not assisted:raise ValueError('Recording this trial requires assisted waves')
        dest=dest/f'recorded-{int(quick_seconds)}s'
    dest.mkdir(parents=True,exist_ok=True)
    if assisted:
        (dest/'trial-spec.json').write_text(json.dumps(dict(question=f'How many reach assigned transport within {quick_seconds:g} seconds?',layout='north_end',routing_policy=routing_policy,inputs=source_hashes,people=m,**departure_spec,**notice_spec,destination_seed=7,relocation_enabled=relocation_enabled,stuck_s=120 if relocation_enabled else None,recovery_search='Connected ordinary walking surfaces, including ramps; spare landing and onward step' if relocation_enabled else None,seconds=quick_seconds,wall_budget_s=600,acceptance='All identities accounted for, cell limit two, only assigned transport arrivals counted, assisted arrivals separately identified; report incomplete at time limit.'),indent=2))
    atlas=json.loads((MODEL/'Arrival-event-north_end-area-atlas.json').read_bytes())
    recorder=None
    if record_assisted:
        note = (departure_spec['release_note'] + ' Stand approaches use prepared walking times. '
                'The handoff waits for physical space; doors and walking ramps have no separate service clock. ')
        note += ('Two-minute queues can trigger relocation along connected walking surfaces to a free onward step.'
                 if relocation_enabled else 'Assisted relocation is disabled.')
        recorder=Recording([dict(p,release_s=float(t)) for p,t in zip(people,rel)],ep,atlas,
                           directory=OUT.parent/'assembly-arrivals'/f'north-{mode_name}-{int(quick_seconds)}s',
                           metadata=dict(routing_policy=routing_policy, movement_source_sha256=source_hashes, assisted_scenario=relocation_enabled, relocation_enabled=relocation_enabled, **departure_spec, **notice_spec,
                                         graph_registration_sha256=graph_digest,
                                         relocation_event_log_complete=True,
                                         relocation_event_timing='after_frame_at_same_time', operating_note=note))
    mode=np.full(m,-1,'i4');station_pick=mode.copy();quiet_pick=mode.copy()
    choice_time=np.full(m,np.nan);seat_stats=np.full((m,2),-1,'i4')
    preference=np.random.default_rng(72).logistic(0,16,m)
    start_cell=cell.copy()
    pitch_start=-1
    bowl=np.array([not p['seat_id'].startswith('FLOOR-') for p in people])
    if adaptive:
        edge_file=CACHE/'choice-edges.npz'
        if not edge_file.exists():
            from .connect import main as prepare_choices
            prepare_choices(choice_edges=True)
        edges=np.load(edge_file)
        branch_field,branch_parent,approaches=station_fields(g,w,edges,field)
        records=edges['seat'];records=records[np.argsort(records[:,0],kind='stable')]
        origins,first=np.unique(records[:,0],return_index=True)
        seat_row=np.searchsorted(origins,cell)
        if not np.array_equal(origins[seat_row],cell):raise ValueError('Missing seat contacts')
        seat_ptr=np.r_[first,len(records)];target=records[:,1];aisle=records[:,2]
        if assisted:
            from . import pitch_grid
            pitch_start=len(xy)
            pitch_seats=cell[~bowl]
            pitch=pitch_grid.build(atlas,g,xy,areas,field,pitch_seats)
            pp=pitch['points']; nodes=len(pp)
            recovery_seen=np.zeros(len(xy)+nodes,'i4');recovery_tag=np.zeros(1,'i4')
            xy=np.vstack((xy,pp))
            z=np.r_[z,np.full(nodes,pitch['level'],dtype=z.dtype)]
            areas=np.r_[areas,np.full(nodes,pitch['area'],dtype=areas.dtype)]
            field=np.hstack((field,pitch['field']))
            parent=np.hstack((parent,pitch['parent']))
            first=pitch['first']
            for e, targets in enumerate(first):
                valid=targets>=0
                parent[e,pitch_seats]=targets
                field[e,pitch_seats]=np.inf
                seats_ok, next_ok=pitch_seats[valid], targets[valid]
                field[e,seats_ok]=field[e,next_ok]+np.maximum(.01,np.linalg.norm(xy[next_ok]-xy[seats_ok],axis=1)/1.25)
            reachable=np.isfinite(field[ep,cell])
            seat_row[~bowl]=-1
            ptr=np.r_[ptr,np.full(pitch_start-base_n,ptr[-1],dtype=ptr.dtype),pitch['ptr'][1:]+ptr[-1]]
            idx=np.r_[idx,pitch['idx']];cost=np.r_[cost,pitch['cost']];portal=np.r_[portal,pitch['portal']]
            occ=np.zeros(len(xy),np.int32)
            source_hashes['pitch_grid.py']=sha256(Path(pitch_grid.__file__).read_bytes()).hexdigest()
        key=np.floor(xy[:,0]/2).astype('i8')+8192*np.floor(xy[:,1]/2).astype('i8')+8192**2*np.rint(z/2).astype('i8')
        _,inverse=np.unique(key,return_inverse=True);bucket=inverse.astype('i4')
        count=np.zeros(bucket.max()+1,'i4')
        if not quick_seconds:recorder=Recording(people,ep,atlas)
    else:
        branch_field=np.zeros((1,1),'f4');branch_parent=np.zeros((1,1),'i4')
        approaches=np.zeros((1,1),bool);bucket=count=seat_row=seat_ptr=target=aisle=np.zeros(1,'i4')
    from hashlib import sha256
    signature=sha256()
    for path in (CACHE/'walk.npz', CACHE/'successors.npy', CACHE/'choice-edges.npz',
                 MODEL/'Local-exit-domains-event-north_end.json',
                 MODEL/'Arrival-event-north_end-area-atlas.json'):
        if path.exists():
            signature.update(str((path.name,path.stat().st_size,path.stat().st_mtime_ns)).encode())
    signature.update(b'wide-disk-v1')
    certificate=CACHE/('row-width-'+signature.hexdigest()[:16]+'.npy')
    if certificate.exists():
        wide=np.load(certificate)
    else:
        contacts=np.load(CACHE/'choice-edges.npz')['seat'] if (CACHE/'choice-edges.npz').exists() else np.empty((0,3),'i4')
        wide=row_passage.lane_offsets(xy,z,areas,base_n,parent,contacts,g['surf_id'],atlas,MODEL,w['anchors'])
        # On/off trials may compute this cache concurrently on their first run.
        from tempfile import NamedTemporaryFile
        with NamedTemporaryFile(dir=CACHE, delete=False) as temp:
            tmp_name=temp.name
            np.save(temp,wide)
        try:
            os.replace(tmp_name,certificate)
        finally:
            Path(tmp_name).unlink(missing_ok=True)
    lanes=np.random.default_rng(93).integers(0,5,m,dtype='i1')
    travel=np.zeros(m)
    speed_totals=np.zeros(5)
    wait_seconds=np.zeros(len(MOVEMENT_COUNT_NAMES))
    wait_since=np.full(m,np.inf)
    detours=detour_state(m)
    if crowd_app is not None:
        notices=app_guidance.CrowdNotices(pitch,pitch_start,field,parent,m,crowd_app=='on')
    notice_routes=notices.args if notices is not None else None
    blocked=np.full(m,-1,'i8')
    last_move=np.zeros(m)
    if quick_seconds:
        observed_xyz=np.column_stack((x,y,height))

    ordered=np.argsort(rel,kind='stable')
    if metered:
        from . import metered_exits
        source_hashes['metered_exits.py']=sha256(Path(metered_exits.__file__).read_bytes()).hexdigest()
        ready,queues=metered_exits.plan(people,atlas,g,xy,z,bowl,rel,ep,field,dest)
        reachable[bowl]=np.isfinite(ready[bowl])
        ordered=ordered[~bowl[ordered]]
    unreachable = ~reachable
    unserved = int(unreachable.sum())
    if recorder:
        recorder.set_unreachable(unreachable)
    print('Starting full run, adaptive =',adaptive,'dynamic_routing =',dynamic_routing,flush=True)
    sim_t=0.;dt=.5
    router=None;replan_steps=0
    if dynamic_routing:
        if not field.flags.writeable:
            field=field.copy()
            parent=parent.copy()
        router=dyn.DynamicRouter(
            base_n,xy,z,areas,ptr,idx,cost,portal,field,
            pitch=pitch if (adaptive and assisted) else None,
            pitch_start=pitch_start,
        )
        replan_steps=max(1,int(round(router.interval_s/dt)))
    limit_s=quick_seconds
    nstep=int(limit_s/dt)+1 if limit_s>0 else 21601
    for step in range(nstep):
        sim_t=step*dt
        pending=ordered[(rel[ordered]<=sim_t)&np.isinf(admitted[ordered])&reachable[ordered]]
        if len(pending):
            admit(pending,admitted,x,y,height,grid,origin,sim_t)
        if metered:
            metered_exits.discharge(sim_t,ready,queues,ep,field,xy,z,grid,origin,cell,x,y,height,admitted,local_exit)
        if step%30==0 and not quick_seconds:
            tracks.append(np.c_[x[sample],y[sample],height[sample]].copy());track_t.append(sim_t)
        if step%1800==0 and step and not quick_seconds:
            shots[int(sim_t)]=(x.copy(),y.copy(),np.isfinite(done))
        finished=np.count_nonzero(np.isfinite(done))+unserved==m
        if recorder and (step%20==0 or finished or step==nstep-1):
            recorder.frame(sim_t,np.column_stack((x,y,height)),admitted,done)
        ids=np.flatnonzero(np.isfinite(admitted)&np.isnan(done))
        if notices is not None and step and sim_t%app_guidance.INTERVAL_S==0 and step<nstep-1:
            notices.update(sim_t, ids, cell, ep, aim, frac, detours[0])
        if assisted and relocation_enabled and step and step%10==0 and step<nstep-1:
            relocations.extend(assisted_wave.relocate(ids,sim_t,cell,aim,frac,x,y,height,ox,oy,previous,waiting,blocked,wait_since,
                mode,ep,field,parent,branch_field,xy,z,base_n,pitch_start,
                ptr,idx,portal,grid,origin,recovery_seen,recovery_tag))
        if quick_seconds:
            position=np.column_stack((x,y,height))
            last_move[np.any(position!=observed_xyz,axis=1)]=sim_t
            observed_xyz=position
            # An independent census of actual positions after each kernel step.
            ij=np.floor(np.column_stack((x[ids],y[ids])).astype('f8')/RES+.5).astype('i8')
            layer=np.floor(height[ids].astype('f8')/HEIGHT_BAND+.5).astype('i8')
            bins=ij[:,0]+8192*ij[:,1]+8192**2*layer
            _,counts=np.unique(bins,return_counts=True)
            peak=int(counts.max()) if len(counts) else 0
            if peak>CELL_LIMIT:raise RuntimeError(f'Physical cell overflow at {sim_t}s: {peak}')
            measured_peak=max(measured_peak,peak);checked_steps+=1;nonempty_steps+=int(bool(len(ids)))
            if step%120==0 or step==nstep-1 or finished:
                stationary = (admitted[ids] <= sim_t - 300) & (last_move[ids] <= sim_t - 300)
                frames_summary.append(dict(t_s=sim_t,walking=len(ids),arrived=int(np.isfinite(done).sum()),
                    unreachable_assignment=unserved,
                    movement_counts=movement_counts(reason_counts),
                    speed_measurement=speed_summary(speed_totals,wait_seconds),
                    active_still_5min=int(np.count_nonzero(stationary)),
                    reached_concourse=int(np.isfinite(local_exit).sum()),bowl_at_concourse=int(np.sum(bowl & np.isfinite(local_exit))),not_yet_admitted=int(np.sum(reachable & np.isinf(admitted)))))
        if metered and (step%120==0 or step==nstep-1 or finished):
            if notices is not None:
                frames_summary[-1]['crowd_notices']=notices.summary()
            passed=bowl & np.isfinite(local_exit);down=passed & np.isnan(done)
            frames_summary[-1].update(bowl_queued=int(sum(bowl & (ready<=sim_t) & ~passed)),
                bowl_transport=int(sum(passed & np.isfinite(done))), bowl_walking_downstream=int(down.sum()),
                bowl_downstream_still_5min=int(sum(down & (local_exit<=sim_t-300) & (last_move<=sim_t-300))))
        if quick_seconds and step and step%600==0:
            print("Simulated minutes", sim_t/60, json.dumps(frames_summary[-1]), flush=True)
        if step==nstep-1 or finished:break
        if not len(ids):continue
        if router is not None and step>0 and step%replan_steps==0:
            unfinished_mask=reachable&np.isnan(done)
            router.update(x[ids],y[ids],height[ids],ep[unfinished_mask],field,parent)
        order_rng.shuffle(ids)
        # Among walkers competing for a vacancy now, serve the longest wait
        # first. Equal waits retain the seeded shuffle. No future cell is held.
        ids=ids[np.argsort(wait_since[ids],kind='stable')]
        xx=x[ids];yy=y[ids]
        bins=np.floor(xx/1.5).astype('i8') + 8192*np.floor(yy/1.5).astype('i8') + (8192**2)*np.rint(height[ids]/1.5).astype('i8')
        keys,inv,cnt=np.unique(bins,return_inverse=True,return_counts=True)
        occ[last]=0;last=cell[ids];np.add.at(occ,last,1)
        if quick_seconds:density_peak=max(density_peak,int(cnt.max()))
        speed[ids]=speed_in_bins(cnt[inv])
        if adaptive:
            count.fill(0);np.add.at(count,bucket[cell[ids]],1)
        travel[ids]=0.
        advance(ids,cell,frac,aim,ep,speed,xy,z,field,parent,ptr,idx,cost,portal,occ,dt,x,y,height,done,rel,sim_t,bridge,areas,visits,base_n,local_exit,
                adaptive,branch_field,branch_parent,approaches,mode,station_pick,choice_time,quiet_pick,
                preference,bucket,count,start_cell,seat_row,seat_ptr,target,aisle,seat_stats,
                ox,oy,grid,origin,previous,waiting,events,lanes,wide,blocked,travel,wait_since,steer,pitch_start,reason_counts,wait_seconds,detours,dynamic_routing,notice_routes)
        # Retain bounded soft separation within the same open grid cell. Narrow
        # source triangles use their exact path and the measured local density.
        sel=ids[(cell[ids]<base_n)&(aim[ids]>=0)&np.isnan(done[ids])]
        if len(sel):
            sx=x[sel];sy=y[sel]
            layer=np.rint(height[sel]/1.5).astype('i8')
            key=np.floor(sx/1.5).astype('i8')+8192*np.floor(sy/1.5).astype('i8')+8192**2*layer
            bins,iv=np.unique(key,return_inverse=True);starts,order=group_index(iv,len(bins))
            dx,dy=separate(sx,sy,iv,order,starts,layer,.70,.10,len(sel),sel)
            scale=np.minimum(1.,np.maximum(0.,dt*speed[sel]-travel[sel])/np.maximum(1e-20,np.hypot(dx,dy)))
            slide_on_floor(sel,x,y,height,ox,oy,dx*scale,dy*scale,xy,areas,cell,aim,grid,origin,travel)
        if quick_seconds:
            measure_step(ids,done,sim_t,dt,speed,travel,speed_totals)
    if quick_seconds:
        from pathlib import Path
        from hashlib import sha256
        outcome = transport_outcome(done, unserved)
        summary=dict(local_retargets=int(events[5]),mid_edge_retargets=int(events[6]),people=m,sim_s=sim_t,**outcome,
                     graph_registration_sha256=graph_digest,local_detours_planned=int(detours[2][0]),
                     dynamic_routing=dynamic_routing,dynamic_replans=int(router.replan_count) if router is not None else 0,
                     unreachable_assignment=unserved,
                     max_active_per_cell=measured_peak,cell_size_m=RES,height_band_m=HEIGHT_BAND,
                     checked_steps=checked_steps,nonempty_steps=nonempty_steps,max_active_per_1_5m_bin=density_peak,
                     blocked_attempts=int(events[0]),resumed_after_wait=int(events[1]),
                     speed_measurement=speed_summary(speed_totals,wait_seconds),
                     movement_counts=movement_counts(reason_counts),
                     lateral_alternatives_completed=int(events[2]),diagonal_alternatives_completed=int(events[3]),
                     row_sideways_cell_moves=int(events[4]),eligible_not_admitted=int(np.sum(reachable&(rel<=sim_t)&np.isinf(admitted))),
                     held_before_scheduled_release=int(np.sum(reachable & (rel>sim_t))),
                     runtime_s=round(time.perf_counter()-start,2),samples=frames_summary,
                     movement_sha256=source_hashes['run_final.py'])
        active=np.isfinite(admitted)&np.isnan(done)
        slots=np.floor(position.astype('f8')/np.array([RES,RES,HEIGHT_BAND])+.5).astype('i8')-origin
        own=np.ravel_multi_index(slots.T,grid.shape)
        snapshot=dest/f'north-{int(quick_seconds)}s-state.npz'
        np.savez_compressed(snapshot,seat=np.array([p['seat_id'] for p in people]),release=rel,admitted=admitted,
                            concourse=local_exit,arrived=done,last_move=last_move,cell=own,blocked=blocked,
                            active=active,unreachable_assignment=unreachable,local=cell>=base_n,endpoint=ep,area=areas[cell])
        if assisted:
            land=queues[-1];anchor=queues[3];successful=land>=0
            counts=[len(np.unique(land[successful&(anchor==a)])) for a in np.unique(anchor[successful])]
            summary.update(pitch_grid_cells=len(pitch['points']),pitch_landing_cells=pitch['landing_count'],
                pitch_reached_exit=int(sum(~bowl&np.isfinite(local_exit))),pitch_arrived=int(sum(~bowl&np.isfinite(done))),
                stand_landings_per_used_anchor=counts)
            moves=np.asarray(relocations,dtype='f8').reshape(-1,5)
            rescued=np.zeros(m,bool);rescued[moves[:,0].astype(int)]=True
            np.savez_compressed(dest/'relocations.npz',person=moves[:,0].astype(int),time_s=moves[:,1],source=moves[:,2].astype(int),target=moves[:,3].astype(int),distance_m=moves[:,4])
            summary.update(relocation_enabled=relocation_enabled,relocations=len(moves),people_relocated=int(rescued.sum()),arrived_after_relocation=int(np.sum(rescued & np.isfinite(done))),arrived_without_relocation=int(np.sum(~rescued & np.isfinite(done))))
        summary['state_file']=snapshot.name
        if notices is not None:
            summary['crowd_notices']=dict(**notices.summary(),eligible_spectators=int((~bowl).sum()),**notice_spec)
        if record_assisted:
            from itertools import chain
            extra_events=notices.events(local_exit) if notices is not None else ()
            recorder.finish(dict(people=m,routing_policy=routing_policy,**outcome,sim_s=sim_t,unreachable_assignment=unserved,relocations=len(moves),relocation_enabled=relocation_enabled,
                overview_bounds_m=[position.min(axis=0).tolist(),position.max(axis=0).tolist()]),chain(relocation_events(moves),extra_events),admitted)
        summary['kernel_files_sha256']=source_hashes
        path=dest/f'north-{int(quick_seconds)}s.json' 
        path.write_text(json.dumps(summary,indent=2))
        print(path,frames_summary[-1],summary['max_active_per_cell'],flush=True)
        return summary
    end=sim_t;arr=np.isfinite(done)
    # place every arrival inside its destination's receiving polygon instead of
    # leaving it on the node, which sits on the boundary
    try:
        import shapely
        regions={o['id']:o for o in atlas['origins']}
        uu=float(atlas['model_units_per_metre'])
        names=('Kai Tak D','Sung Wong Toi D','Bus passenger area','Arena parking pedestrian exit')
        rng2=np.random.default_rng(11)
        for i,name in enumerate(names):
            if name not in regions:
                continue
            sel=np.flatnonzero(arr&(ep==i))
            if not len(sel):
                continue
            poly=shape(regions[name]['spawn_region']).buffer(-0.35*uu)
            if poly.is_empty:
                continue
            b=poly.bounds
            got=[]
            need=len(sel)
            for _ in range(40):
                n=max(need*3,64)
                px=rng2.uniform(b[0],b[2],n);py=rng2.uniform(b[1],b[3],n)
                ok=shapely.intersects_xy(poly,px,py)
                got.extend(zip(px[ok],py[ok]))
                if len(got)>=need:
                    break
            if not got:
                continue
            gx=np.array([g[0] for g in got[:need]])/uu
            gy=np.array([g[1] for g in got[:need]])/uu
            x[sel]=gx;y[sel]=gy
    except Exception as exc:
        print('arrival seating skipped:',type(exc).__name__,exc,flush=True)
    shots[int(end)]=(x.copy(),y.copy(),arr)
    t90=float(np.partition(np.where(arr,done,np.inf),int(np.ceil(.9*m))-1)[int(np.ceil(.9*m))-1])
    log=dict(people=m,reachable=int(reachable.sum()),arrived=int(arr.sum()),unfinished=int((~arr).sum()),passed_local_exit=int(np.isfinite(local_exit).sum()),sim_s=end,t90_s=t90 if np.isfinite(t90) else None,
             movement_counts=movement_counts(reason_counts),
             endpoints=[dict(name=name,assigned=int(sum(ep==i)),arrived=int(sum(arr&(ep==i)))) for i,(name,_) in enumerate(ENDPOINTS)],
             bridge_users=[int((visits[:,i]>0).sum()) for i in range(2)],wall_s=round(time.perf_counter()-start,1))
    if adaptive:
        def aisle_for(person, node):
            row=seat_row[person];lo,hi=seat_ptr[row:row+2]
            hit=aisle[lo:hi][target[lo:hi]==node]
            return int(hit[0]) if len(hit) else -1
        actual=np.array([aisle_for(i,j) for i,j in enumerate(seat_stats[:,0])])
        quiet=np.array([aisle_for(i,j) for i,j in enumerate(seat_stats[:,1])])
        shortest=np.array([aisle_for(i,j) for i,j in enumerate(parent[ep,start_cell])])
        log['seat_departures']=dict(different_from_shortest=int(sum(actual!=shortest)),
                                    changed_by_visible_traffic=int(sum(actual!=quiet)))
        log['station_decisions']=[dict(offered=int(sum((ep==e)&(station_pick>=0))),
            chose_bridge=int(sum((ep==e)&(station_pick==1))),
            changed_by_visible_traffic=int(sum((ep==e)&(station_pick!=quiet_pick)))) for e in range(2)]
        np.savez_compressed(dest/'decisions.npz',station_pick=station_pick,choice_time=choice_time,
                            station_without_traffic=quiet_pick,aisle=actual,aisle_without_traffic=quiet,shortest_aisle=shortest)
        events=((int(i),float(choice_time[i]),'route_choice',json.dumps({'choice':'bridge' if station_pick[i] else 'bypass'}))
                for i in np.flatnonzero(station_pick>=0))
        recorder.finish(log,events,admitted)
    np.savez_compressed(dest/'final-state.npz',seat_id=[p['seat_id'] for p in people],cell=cell,ep=ep,x=x,y=y,height=height,end_t=done,local_exit=local_exit,bridge_entries=visits)
    np.savez_compressed(dest/'sampled-tracks.npz',person=sample,time=track_t,xyz=tracks)
    if len(shots)>6:shots.pop(next(iter(shots)))
    plot(shots,atlas,atlas['model_units_per_metre'],dest)
    (dest/'final-log.json').write_text(json.dumps(log,indent=2));print(log,flush=True)
    if adaptive:
        from .review_adaptive import main as review
        review()
def plot(shots, atlas, u, dest):
    rings = []
    for nd in atlas['body_nodes']:
        gg = shape(atlas['areas'][nd['area_index']]['geometry'])
        for p in getattr(gg, 'geoms', [gg]):
            if p.geom_type == 'Polygon':
                rings.append([(x / u, y / u) for x, y in p.exterior.coords])
    xs = [x for r in rings for x, y in r]; ys = [y for r in rings for x, y in r]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    keys = sorted(shots)
    tiles = []
    sc = 620 / max(x1 - x0, y1 - y0)
    tw, th = int((x1 - x0) * sc) + 40, int((y1 - y0) * sc) + 40
    for k in keys:
        sx, sy, arr = shots[k]
        img = Image.new('RGB', (tw, th), '#0b1319')
        d = ImageDraw.Draw(img, 'RGBA')

        def T(x, y):
            return (20 + (x - x0) * sc, th - 20 - (y - y0) * sc)

        for r in rings:
            d.polygon([T(x, y) for x, y in r], fill=(100, 120, 140, 40))
        n_move = 0
        for i in range(len(sx)):
            if arr[i]:
                col = (250, 200, 80, 200)
            else:
                col = (80, 220, 140, 200)
                n_move += 1
            p = T(sx[i], sy[i])
            d.ellipse([p[0] - 1, p[1] - 1, p[0] + 1, p[1] + 1], fill=col)
        d.text((14, 10), f't = {k/60:.0f} min   in venue {n_move:,}   out {int(arr.sum()):,}',
               fill=(230, 240, 250, 255))
        tiles.append(img)
    cols = 3
    rows = (len(tiles) + cols - 1) // cols
    W, H = tw * cols, th * rows
    sheet = Image.new('RGB', (W, H), '#05080c')
    for i, im in enumerate(tiles):
        sheet.paste(im, ((i % cols) * tw, (i // cols) * th))
    path = dest / 'timeline.png'
    sheet.save(path)
    print('  timeline:', path)



if __name__=='__main__':
    from numba import set_num_threads
    import sys
    import argparse
    parser=argparse.ArgumentParser()
    parser.add_argument('--adaptive',action='store_true')
    parser.add_argument('--quick-seconds',type=float,default=float(os.environ.get('SIM_LIMIT_S','0') or 0))
    parser.add_argument('--metered-bowl',action='store_true')
    parser.add_argument('--local-steering',action='store_true')
    parser.add_argument('--assisted-waves',action='store_true')
    parser.add_argument('--record-assisted',action='store_true')
    parser.add_argument('--relocation',choices=('on','off'),default='on')
    parser.add_argument('--departure', choices=('waves','at-end','prepared'), default='waves')
    parser.add_argument('--routing', choices=('dynamic','static'), default='dynamic')
    args=parser.parse_args()
    if args.quick_seconds<0:parser.error('Duration must be nonnegative.')
    set_num_threads(8);main(args.adaptive,args.quick_seconds,args.metered_bowl,args.local_steering,args.assisted_waves,args.record_assisted,
                            relocation_enabled=args.relocation=='on', departure=args.departure,
                            dynamic_routing=args.routing=='dynamic')







