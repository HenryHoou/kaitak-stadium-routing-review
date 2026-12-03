"""Atomic cell transfers for one movement round. All working state expires this round."""
import numpy as np
from numba import njit


@njit(cache=True)
def _slot(key, keys):
    mask=len(keys)-1
    # Physical IDs have regular strides across storeys.
    h=(key^(key>>16))*2654435761 & mask
    while keys[h]!=-1 and keys[h]!=key:
        h=(h+1)&mask
    keys[h]=key
    return h


@njit(cache=True)
def settle(src,dst,occupancy,limit):
    """Move vacancies upstream, then rotate closed rings of the remaining moves.

    Incoming lists preserve the caller's tie-breaking order. A feeder waiting
    outside a full ring cannot displace the move that makes the ring possible.
    """
    size=4
    while size<4*len(src):size*=2
    keys=np.full(size,-1,np.int64)
    head=np.full(size,-1,np.int32)
    previous=np.empty(len(src),np.int32)
    source_slot=np.empty(len(src),np.int32)
    accepted=src==dst
    for i in range(len(src)-1,-1,-1):
        if accepted[i]:continue
        a=_slot(src[i],keys); b=_slot(dst[i],keys)
        source_slot[i]=a
        previous[i]=head[b];head[b]=i

    # One free place moves along a whole chain; only this round's departures
    # can create another free place. A stationary occupant stays in the count.
    for k in range(size):
        while head[k]>=0 and occupancy[keys[k]]<limit:
            h=k
            while head[h]>=0:
                i=head[h];head[h]=previous[i]
                accepted[i]=True
                occupancy[keys[h]]+=1
                h=source_slot[i]
                occupancy[keys[h]]-=1

    # Follow pending edges in reverse. Returning to any vertex on the current
    # path closes a ring. Its rotation leaves every cell's occupancy unchanged.
    exhausted=-2
    depth=np.full(size,-1,np.int32)
    stack=np.empty(len(src)+1,np.int32)
    via=np.empty(len(src)+1,np.int32)
    for k in range(size):
        if head[k]<0 or depth[k]!=-1:continue
        top=0;stack[0]=k;depth[k]=0
        while top>=0:
            h=stack[top];i=head[h]
            if i<0:
                depth[h]=exhausted;top-=1
                continue
            head[h]=previous[i];a=source_slot[i]
            if depth[a]==exhausted:continue
            if depth[a]<0:
                top+=1;stack[top]=a;depth[a]=top;via[top]=i
                continue
            accepted[i]=True
            while top>depth[a]:
                accepted[via[top]]=True
                depth[stack[top]]=-1;top-=1
    return accepted
