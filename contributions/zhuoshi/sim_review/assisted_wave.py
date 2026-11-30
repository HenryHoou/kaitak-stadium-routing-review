"""Optional local relocation after two minutes without forward progress."""
import numpy as np
from numba import njit
from .run_final import CELL_LIMIT, clear_segment, space


def releases(n,seed=1201):
    rng=np.random.default_rng(seed)
    t=np.empty(n)
    for start,group in zip(np.linspace(0,1180,20),np.array_split(rng.permutation(n),20)):
        t[group]=start+rng.uniform(0,20,len(group))
    return t


@njit(cache=True)
def find_landing(start, old, field, xy, z, ptr, idx, portal, grid, origin,
                 pitch_start, seen, tag):
    """Search outward along connected walking edges, then commit a free onward step."""
    queue = [(start, 0.)]
    seen[start] = tag
    head = 0
    while head < len(queue):
        node, distance = queue[head]
        head += 1
        here = space(xy[node, 0], xy[node, 1], z[node], origin)
        can_land = node != start and here != old and grid[here] < CELL_LIMIT
        best = -1
        best_cost = np.inf
        for edge in range(ptr[node], ptr[node + 1]):
            other = idx[edge]
            # Concert-floor thresholds are registered ordinary walking contacts.
            if portal[edge] and node < pitch_start:
                continue
            if other >= len(field) or not np.isfinite(field[other]):
                continue
            if can_land and field[other] < field[node] and field[other] < best_cost:
                target = space(xy[other, 0], xy[other, 1], z[other], origin)
                if target != here and target != old and grid[target] < CELL_LIMIT:
                    if clear_segment(grid, origin, xy[node, 0], xy[node, 1], z[node],
                                     xy[other, 0], xy[other, 1], z[other]):
                        best, best_cost = other, field[other]
            if seen[other] != tag and field[other] > 0:
                seen[other] = tag
                length = np.hypot(np.hypot(xy[other, 0] - xy[node, 0],
                                           xy[other, 1] - xy[node, 1]), z[other] - z[node])
                queue.append((np.int64(other), distance + length))
        if best >= 0:
            return node, best, distance
    return -1, -1, 0.


@njit(cache=True)
def relocate(ids, clock, cell, aim, frac, x, y, h, ox, oy, previous, waiting,
             blocked, wait_since, mode, ep, field, parent, bfield, xy, z, base,
             pitch_start, ptr, idx, portal, grid, origin, seen, tags):
    log = []
    for i in ids:
        if not waiting[i] or clock - wait_since[i] < 120:
            continue
        c = cell[i]
        r = mode[i]
        f = field[ep[i]] if r < 0 else bfield[r]
        seed = c
        if base <= c < pitch_start:
            # Exact seat anchors have a validated directed first step into the pitch grid.
            seed = parent[ep[i], c]
            if seed < pitch_start:
                continue
        elif frac[i] > 0 and aim[i] >= 0:
            # Start at the near end of the occupied walking edge. Facility rides
            # are handled by movement, not crossed by the recovery search.
            j = aim[i]
            if frac[i] > .5:
                for edge in range(ptr[c], ptr[c + 1]):
                    if idx[edge] == j and (not portal[edge] or c >= pitch_start):
                        seed = j
                        break
        old = space(x[i], y[i], h[i], origin)
        tags[0] += 1
        landing, onward, distance = find_landing(seed, old, f, xy, z, ptr, idx,
                                                portal, grid, origin, pitch_start, seen, tags[0])
        if landing < 0:
            continue
        distance += np.hypot(np.hypot(x[i] - xy[seed, 0], y[i] - xy[seed, 1]), h[i] - z[seed])
        dest = space(xy[landing, 0], xy[landing, 1], z[landing], origin)
        grid[old] -= 1
        grid[dest] += 1
        x[i], y[i], h[i] = xy[landing, 0], xy[landing, 1], z[landing]
        cell[i], aim[i], previous[i] = landing, onward, -1
        frac[i], ox[i], oy[i] = 0., 0., 0.
        waiting[i], blocked[i], wait_since[i] = False, -1, np.inf
        log.append((float(i), clock, float(c), float(landing), distance))
    return log
