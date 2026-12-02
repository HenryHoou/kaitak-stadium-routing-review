"""One twin session = one run: M3 estimator + M4 engine fed by reading batches. No I/O here, so the
service (m2_service/app.py) and the offline experiments (testbed/experiment.py) run identical logic."""
from contracts.schemas import Guidance
from m3_state.estimator import StateEstimator
from m4_guidance.engine import GuidanceEngine


class Rejected(ValueError):
    """A batch that breaks the contract: unknown ID, zone without a camera, or a repeated sequence number."""


def public(g):
    return Guidance(**g).model_dump()


class TwinSession:
    def __init__(self, venue, run_id, approval="manual", exact_camera_counts=False, guidance_policy="balanced", sensor_cv=None):
        self.v, self.run_id, self.approval = venue, run_id, approval
        self.est = StateEstimator(venue, exact_camera_counts=exact_camera_counts, sensor_cv=sensor_cv)
        self.eng = GuidanceEngine(venue, run_id, policy=guidance_policy)
        self.closed = set()
        self.seq, self.t = -1, 0.0
        self.guidance = {}
        self.state = None
        self.counting = set(venue.counting_lines)

    @classmethod
    def from_config(cls, venue, run_id, cfg):
        return cls(venue, run_id, cfg.approval,
                   exact_camera_counts=(cfg.backend == "jupedsim" and cfg.camera_noise_sd == 0),
                   guidance_policy=cfg.guidance_policy,
                   sensor_cv=(cfg.camera_noise_sd if cfg.backend == "jupedsim" and cfg.camera_noise_sd > 0 else None))

    def set_facility(self, zone_id, status):
        if zone_id not in self.v.gates:
            matches=[g for g in self.v.gates if zone_id in self.v.zones[g].get('reference_aliases',[])]
            if len(matches)==1:zone_id=matches[0]
        if zone_id not in self.v.gates:
            raise Rejected(f"{zone_id} is not a gate in the venue manifest")
        if (zone_id in self.closed) == (status == "closed"):
            return None
        (self.closed.add if status == "closed" else self.closed.discard)(zone_id)
        # The pending plan and its compliance sampling window use the old gate
        # configuration. A replacement plan still needs its own approval.
        self.eng.track = None
        for display, gate in list(self.eng.active.items()):
            if gate in self.closed:
                del self.eng.active[display]
                self.eng.assigned[display] = self.eng.default[display]
        self.eng.unplanned.update(self.closed.intersection(self.eng.assigned.values()))
        withdrawn = self.supersede_pending("rule:facility-changed")
        if self.state:
            self.state = {**self.state, **self.control_state()}
        return withdrawn

    def supersede_pending(self, reason):
        proposal = self.eng.pending
        if proposal is None:
            return None
        self.eng.pending = None
        proposal.update(status="superseded", decided_t_s=self.t, decided_by=reason)
        if self.state:
            self.state = {**self.state, "pending_guidance": None}
        return self._keep(proposal)

    def control_state(self):
        return {
            "facilities": {g: ("closed" if g in self.closed else "open") for g in self.v.gates},
            "displays": {d: g for d, g in self.eng.assigned.items() if g not in self.closed},
            "redirected": sorted(d for d, g in self.eng.active.items() if g != self.eng.default[d]),
            "pending_guidance": self.eng.pending["id"] if self.eng.pending else None,
        }

    def actuation(self):
        """What the venue (or the testbed) must apply: approved display messages and closed gates."""
        return {"displays": dict(self.eng.active), "closed": sorted(self.closed)}

    def ingest(self, batch):
        """Returns (state, changed guidance records)."""
        v = self.v
        if batch.seq <= self.seq:
            raise Rejected(f"sequence {batch.seq} already received (last {self.seq})")
        if batch.t_s < self.t:
            raise Rejected(f"simulation time {batch.t_s} precedes the last reading at {self.t}")
        bad = [c.zone_id for c in batch.zone_counts if c.zone_id not in v.zones or not v.zones[c.zone_id]["monitored"]]
        bad += [c.line_id for c in batch.line_counts if c.line_id not in self.counting]
        if bad:
            raise Rejected(f"IDs not in the manifest as camera zones or counting lines: {bad[:5]}")
        self.seq, self.t = batch.seq, batch.t_s
        zones = self.est.update(batch.t_s, {c.zone_id: c.count for c in batch.zone_counts},
                                {c.line_id: (c.forward, c.backward) for c in batch.line_counts}, self.closed)
        self.eng.observe(batch.t_s, self.est.display_pass, self.est.line_net)
        events = []
        if self.approval != "none":
            for g in self.eng.step(batch.t_s, zones, self.closed):
                events.append(self._keep(g))
                if g["status"] == "proposed" and self.approval == "auto":
                    events.append(self.decide("approve", "rule:auto"))
        flows = {}
        for e in v.edges:
            f = self.est.rate.get((e["from"], e["to"]), 0.0) - self.est.rate.get((e["to"], e["from"]), 0.0)
            if abs(f) > 0.01:
                flows[e["line_id"]] = round(f, 2)
        kpis = self.est.kpis(zones)
        self.state = {
            "run_id": self.run_id, "seq": batch.seq, "t_s": batch.t_s, "ts": batch.ts, "zones": zones, "kpis": kpis,
            **self.control_state(),
            "gate_arrivals": {g: round(n, 0) for g, n in self.est.gate_in.items()}, "flows": flows,
            "compliance": self.eng.compliance, "latency_ms": None,
        }
        return self.state, events

    def decide(self, action, by, drop_zones=()):
        g = self.eng.decide(self.t, action, by, drop_zones, self.est.display_pass, self.est.line_net)
        if g and self.state:
            self.state = {**self.state, **self.control_state()}
        return self._keep(g) if g else None

    def _keep(self, g):
        self.guidance[g["id"]] = public(g)
        return self.guidance[g["id"]]
