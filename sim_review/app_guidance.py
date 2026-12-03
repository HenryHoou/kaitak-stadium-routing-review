"""Optional course experiment: a crowd notice before choosing a concert-floor exit."""
import json

import numpy as np
from scipy.sparse import csr_matrix
from scipy.sparse.csgraph import dijkstra


INTERVAL_S = 10
SENSOR_WALK_S = 4.
BUSY_OCCUPANCY = .08
QUIETER_RATIO = .75
MAX_EXTRA_WALK_S = 60.
UPTAKE = .5
SEED = 1907


def make_routes(pitch, start, field, parent):
    """Constrain each candidate to its own registered threshold and real walking edges."""
    src, dst, cost, entry, landings, back, crossing = pitch["edges"]
    n = len(pitch["points"])
    tags = pitch["exit_index"]
    gates = np.unique(tags)
    if not np.array_equal(gates, np.arange(len(gates))) or len(gates) < 2:
        raise ValueError("The experiment needs multiple distinct registered pitch exits.")
    total = start+n
    landing_gate = np.full(start, -1, np.int16)
    distances = np.full((len(gates), total), np.inf, np.float32)
    successors = np.full((len(gates), total), -1, np.int32)
    for gate in gates:
        used = tags == gate
        targets = landings[back[used]]
        if np.any(landing_gate[targets] >= 0):
            raise ValueError("Ambiguous landing shared between exit thresholds.")
        landing_gate[targets] = gate
        # Only use receivers from which every assigned destination remains reachable.
        allowed = used & np.isfinite(field[:, landings[back]]).all(axis=0)
        if not allowed.any():
            raise ValueError("No eligible alternative receiver.")
        chosen_entries = entry[allowed]
        chosen_landings = landings[back[allowed]]
        count = len(chosen_entries)
        virtual = np.arange(n, n+count, dtype=np.int32)
        sink = n+count
        rows = np.r_[dst, virtual, np.full(count, sink)]
        cols = np.r_[src, chosen_entries, virtual]
        # Positive terminal offset distinguishes the handoff from a final transport sink.
        weights = np.r_[cost, crossing[allowed], np.ones(count)]
        rev = csr_matrix((weights, (rows, cols)), shape=(sink+1,sink+1))
        dist, pred = dijkstra(rev, directed=True, indices=sink, return_predecessors=True)
        nxt = pred[:n].astype(np.int32)
        outside = nxt >= n
        nxt[(nxt >= 0) & ~outside] += start
        nxt[outside] = chosen_landings[nxt[outside]-n]
        distances[gate, start:] = dist[:n]
        distances[gate, chosen_landings] = 1.
        successors[gate, start:] = nxt
    original = np.full((len(field),n), -1, np.int16)
    for ep in range(len(field)):
        # The original path already includes the person's assigned downstream destination.
        for node in np.argsort(field[ep,start:],kind="stable"):
            nxt = parent[ep,start+node]
            if nxt >= start:
                original[ep,node] = original[ep,nxt-start]
            elif nxt >= 0:
                original[ep,node] = landing_gate[nxt]
    return distances, successors, landing_gate, original


class CrowdNotices:
    def __init__(self, pitch, start, field, parent, population, enabled):
        self.start = start
        self.enabled = enabled
        distances, successors, landing_gate, self.original = make_routes(pitch, start, field, parent)
        self.distance = distances[:, start:]
        nearest = np.argmin(self.distance, axis=0)
        self.sensor = np.where(self.distance.min(axis=0) <= SENSOR_WALK_S+1., nearest, -1)
        self.sensor_cells = np.bincount(self.sensor[self.sensor >= 0], minlength=len(distances))
        if (self.sensor_cells == 0).any():
            raise ValueError("A registered opening has no observable approach cells.")
        self.accepts = np.random.default_rng(SEED).random(population) < UPTAKE
        self.offered = np.full(population, -1, np.int16)
        self.previous = self.offered.copy()
        self.notice_time = np.full(population, np.nan)
        self.chosen = self.offered.copy()
        self.actual = self.offered.copy()
        self.args = (self.chosen, distances, successors, landing_gate, self.actual)

    def update(self, clock, ids, cell, endpoint, aim, fraction, detours):
        pitch_ids = ids[cell[ids] >= self.start]
        if not self.enabled or not len(pitch_ids):
            return
        observed = self.sensor[cell[pitch_ids]-self.start]
        load = np.bincount(observed[observed >= 0], minlength=len(self.sensor_cells)) / self.sensor_cells
        candidates = pitch_ids[(self.offered[pitch_ids] < 0) &
                               ((aim[pitch_ids] < 0) | (aim[pitch_ids] >= self.start))]
        nodes = cell[candidates]-self.start
        planned = self.original[endpoint[candidates],nodes]
        valid = planned >= 0
        candidates, nodes, planned = candidates[valid], nodes[valid], planned[valid]
        if not len(nodes):
            return
        # Walkers compare aggregate current conditions. They receive at most one offer.
        own_time = self.distance[planned,nodes]
        feasible = (np.isfinite(self.distance[:, nodes]) &
                    (self.distance[:, nodes] <= own_time+MAX_EXTRA_WALK_S) &
                    (load[:,None] < load[planned]*QUIETER_RATIO) &
                    (load[planned] >= BUSY_OCCUPANCY))
        use = feasible.any(axis=0)
        targets = np.argmin(np.where(feasible[:,use], load[:,None], np.inf), axis=0)
        recipients = candidates[use]
        self.offered[recipients] = targets
        self.previous[recipients] = planned[use]
        self.notice_time[recipients] = clock
        following = recipients[self.accepts[recipients]]
        self.chosen[following] = self.offered[following]
        # Finish any partially walked segment before acting on a new choice.
        aim[following[fraction[following] == 0]] = -1
        detours[following,0] = 0

    def summary(self):
        accepted = self.chosen >= 0
        return dict(enabled=self.enabled, unique_recipients=int((self.offered>=0).sum()),
                    accepted=int(accepted.sum()), actual_passages=int((self.actual>=0).sum()),
                    accepted_and_used_alternative=int((accepted & (self.actual==self.chosen)).sum()))

    def events(self, crossed_at):
        for i in np.flatnonzero(self.offered>=0):
            yield int(i),float(self.notice_time[i]),"crowd_notice",json.dumps(dict(
                original=int(self.previous[i]), suggested=int(self.offered[i]), accepted=bool(self.chosen[i]>=0)))
        for i in np.flatnonzero(self.actual>=0):
            yield int(i),float(crossed_at[i]),"pitch_exit",json.dumps(dict(passage=int(self.actual[i])))
