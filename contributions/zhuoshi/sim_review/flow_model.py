"""Spatial bins and bounded separation used by the full-venue runner."""
import math
import numpy as np
from numba import njit, prange
from .paths import DEMAND

@njit(cache=True)
def group_index(binf, n):
    counts = np.zeros(n + 1, np.int64)
    for i in range(binf.shape[0]):
        counts[binf[i] + 1] += 1
    starts = np.cumsum(counts)
    order = np.empty(binf.shape[0], np.int64)
    pos = starts.copy()
    for i in range(binf.shape[0]):
        b = binf[i]
        order[pos[b]] = i
        pos[b] += 1
    return starts, order


@njit(cache=True, parallel=True)
def separate(x, y, binf, order, starts, same, rsum, cap, n, person_ids=None):
    """Apply and return bounded displacements from a single snapshot."""
    source_x = x.copy()
    source_y = y.copy()
    for i in prange(n):
        b = binf[i]
        px = 0.0; py = 0.0; cnt = 0
        for k in range(starts[b], starts[b + 1]):
            j = order[k]
            if j == i or same[i] != same[j]:
                continue
            dx = source_x[i] - source_x[j]; dy = source_y[i] - source_y[j]
            d2 = dx * dx + dy * dy
            if d2 < 1e-8:
                # An overlapping pair gets opposite nudges, even when the
                # caller shuffles the processing order between time steps.
                first = i if person_ids is None else person_ids[i]
                second = j if person_ids is None else person_ids[j]
                sign = 1 if first < second else -1
                px += sign * 0.008; py += sign * 0.004; cnt += 1
                continue
            if d2 < rsum * rsum:
                d = math.sqrt(d2)
                ov = (rsum - d) * 0.5
                px += dx / d * ov; py += dy / d * ov; cnt += 1
        if cnt:
            m = math.sqrt(px * px + py * py)
            if m > cap:
                px *= cap / m; py *= cap / m
            x[i] += px; y[i] += py
    return x - source_x, y - source_y
