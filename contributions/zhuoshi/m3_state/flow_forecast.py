"""Compiled execution of the existing ordered M3 flow-balance forecast.

This accelerates the twin's estimator, not the independent microscopic crowd.
The edge order, capacities, state equations and downstream-room checks are
identical to the reference Python implementation.
"""
import math
import numpy as np
from numba import njit


@njit(cache=True)
def ordered_forecast(x,area,length,origin,gate,starts,ends,width,rate,out_rate,degree,
                     closed,connector_cap,flow_per_m,gate_share,jam,horizon,dt):
    x=x.copy();n=len(x)
    for _ in range(int(horizon/dt)):
        dx=np.zeros(n);room=np.maximum(jam*area-x,0.);leave=np.empty(n)
        for i in range(n):
            speed=max(.1,1.34*(1.-math.exp(-1.913*(1./max(x[i]/area[i],.05)-1./5.4))))
            leave[i]=min(1.,speed*dt/length[i])
        for k in range(len(starts)):
            a,b=starts[k],ends[k]
            if origin[a]:want=rate[k]*dt
            else:
                share=rate[k]/out_rate[a] if out_rate[a]>1e-3 else 1./degree[a]
                want=share*x[a]*leave[a]
            cap=min(width[k]*flow_per_m*dt,connector_cap[k])
            if gate[b]:cap=0. if closed[b] else cap*gate_share
            moved=max(0.,min(want,cap,x[a]+dx[a],room[b]-dx[b]))
            dx[a]-=moved;dx[b]+=moved
        for i in range(n):
            x[i]=max(x[i]+dx[i],0.)
            if gate[i]:x[i]*=math.exp(-dt/10.)
    return x


class CompiledForecast:
    def __init__(self,venue):
        self.v=venue;self.moves=list(venue.moves)
        self.a=np.array([venue.index[a] for a,b in self.moves],np.int32)
        self.b=np.array([venue.index[b] for a,b in self.moves],np.int32)
        self.width=np.array([venue.moves[m][0]['width_m'] for m in self.moves],float)
        self.degree=np.array([len(venue.out[z]) for z in venue.zone_ids],np.int32)
        self.connector=np.array([bool(venue.moves[m][0]['counting'] and venue.zones[m[0]].get('connects_levels',False)) for m in self.moves],bool)

    def __call__(self,est,closed,horizon,dt,limit_connectors):
        rates=np.array([est.rate[m] for m in self.moves],float)
        totals=np.bincount(self.a,weights=rates,minlength=len(est.x))
        caps=np.where(self.connector,rates*dt,np.inf) if limit_connectors else np.full(len(rates),np.inf)
        closed_mask=np.array([z in closed for z in self.v.zone_ids],bool)
        return ordered_forecast(est.x,est.area,est.length,est.is_origin,est.is_gate,
            self.a,self.b,self.width,rates,totals,self.degree,closed_mask,caps,
            est.flow_per_m,est.gate_share,est.jam,horizon,dt)
