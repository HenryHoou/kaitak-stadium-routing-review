"""JuPedSim backend for the existing M2 scenario runner. All times are simulated seconds."""
import heapq
import math
from collections import Counter

import jupedsim as jps
import numpy as np
from shapely.geometry import Point

from testbed.micro_layout import MicroLayout
from testbed.calibration import read_calibration, sample_measurements


class JuPedSimTestbed:
    DT = 0.1

    def __init__(self, seed, p_follow, venue, camera_noise_sd=0.0, line_detection=1.0):
        self.v = venue
        self.camera_noise_sd = camera_noise_sd
        self.line_detection = line_detection
        self.sensor_rng = np.random.default_rng(np.random.SeedSequence(seed).spawn(1)[0])
        self.layout = MicroLayout(venue)
        self.sim = jps.Simulation(model=jps.CollisionFreeSpeedModel(), geometry=self.layout.walk, dt=self.DT)
        self.dist, self.next = venue.routes()
        self.closed = set()
        self.messages = {}
        self.route_reason = {}  # Latest cause of a changed destination for the display-only trajectory view.
        self.display_at = {d["at_line"]: d for d in venue.displays.values()}
        self.exit_stages = {g: self.sim.add_exit_stage(poly) for g, poly in self.layout.exits.items()}
        self.waypoints = {}
        self.journeys = {}
        self.tick = 0
        self.t = 0
        self.events = []
        self.active = {}  # JuPedSim ID -> stable spectator index
        self.previous = {}
        self.gate_totals = Counter()
        self.exit_times = []
        self.pending = []
        seats = [(z, self.layout.spawn_point(z, xy)) for z, points in self.layout.spawns.items() for xy in points]
        self.n = len(seats)
        if not self.n:
            raise ValueError("M1 has no occupied seats")
        rng = np.random.default_rng(seed)
        self.calibration = read_calibration(venue) or {}
        self.speed = (sample_measurements(rng, self.calibration["free_speed_m_s"], self.n) if "free_speed_m_s" in self.calibration
                      else np.clip(rng.normal(1.34, 0.16, self.n), 0.7, 1.8))
        self.follow = rng.random(self.n) < p_follow
        delays = (sample_measurements(rng, self.calibration["start_delay_s"], self.n) if "start_delay_s" in self.calibration
                  else np.minimum(rng.lognormal(math.log(75), 0.7, self.n), 600))
        self.seats = seats
        self.zones = np.array([venue.index[z] for z, _ in seats])
        self.targets = [venue.nearest_gate(z, self.dist) for z, _ in seats]
        if None in self.targets:
            raise ValueError("An occupied M1 zone has no reachable exit")
        self.pending = [(math.ceil(delay / self.DT), i) for i, delay in enumerate(delays)]
        heapq.heapify(self.pending)
        self.exposed = set()
        self.followed = set()
        self.seen = set()

    def _journey(self, zone, gate):
        key = zone, gate
        if key not in self.journeys:
            stages = []
            while zone != gate:
                downstream = self.next[zone][gate]
                edge, _ = self.v.moves[zone, downstream]
                # The pitch is split into camera zones on the same open floor.
                # Forcing everyone to touch the middle of an imaginary boundary
                # creates a head-on queue across the pitch. Aim at the tunnel instead.
                a, b = self.v.zones[zone], self.v.zones[downstream]
                open_floor = a["type"] == b["type"] == "floor" and a["level"] == b["level"] and not edge["counting"]
                if not edge.get("waypoint_required", not open_floor):
                    zone = downstream
                    continue
                line = edge["line_id"]
                if line not in self.waypoints:
                    radius = min(2.5, edge["width_m"] * 0.35)
                    self.waypoints[line] = self.sim.add_waypoint_stage(self.layout.midpoints[line], radius)
                stages.append(self.waypoints[line])
                zone = downstream
            stages.append(self.exit_stages[gate])
            journey = jps.JourneyDescription(stages)
            for a, b in zip(stages, stages[1:]):
                journey.set_transition_for_stage(a, jps.Transition.create_fixed_transition(b))
            self.journeys[key] = self.sim.add_journey(journey), stages[0]
        return self.journeys[key]

    def _event(self, kind, person, **fields):
        self.events.append({"t_s": round(self.tick * self.DT, 1), "type": kind, "person": person, **fields})

    def _release(self):
        while self.pending and self.pending[0][0] <= self.tick:
            _, i = heapq.heappop(self.pending)
            z, xy = self.seats[i]
            target = self.targets[i]
            journey, stage = self._journey(z, target)
            params = jps.CollisionFreeSpeedModelAgentParameters(position=xy, desired_speed=self.speed[i],
                                                                journey_id=journey, stage_id=stage)
            try:
                agent = self.sim.add_agent(params)
            except RuntimeError as exc:
                # A passing spectator can temporarily occupy a seat at its release time.
                if "too close to agent (" not in str(exc).lower():
                    raise
                heapq.heappush(self.pending, (self.tick + round(1 / self.DT), i))
                continue
            self.active[agent] = i
            self.previous[agent] = xy
            self._event("release", i, xy=xy)

    def set_guidance(self, messages):
        self.messages = dict(messages)

    def set_closed(self, gates):
        closed = set(gates)
        if closed == self.closed:
            return
        if not closed <= set(self.v.gates):
            raise ValueError(f"Unknown closed exits: {closed - set(self.v.gates)}")
        self.closed = closed
        self._avoid_closed_gates()

    def _avoid_closed_gates(self):
        if not self.closed:
            return
        available = set(self.v.gates) - self.closed
        if not available:
            return
        for agent, i in self.active.items():
            target = self.targets[i]
            if target not in self.closed:
                continue
            zone = self.v.zone_ids[self.zones[i]]
            if zone != target and zone not in self.v.zones[target]["neighbors"]:
                continue  # A spectator sees the closure on approaching the gate.
            # M1 gate zones are terminal nodes. Walk back through their entrance.
            if zone in self.v.gates:
                zone = self.v.zones[zone]["neighbors"][0]
            target = self.v.nearest_gate(zone, self.dist, available)
            previous_gate = self.targets[i]
            self._retarget(agent, i, zone, target)
            self.route_reason[i] = 3
            self._event("closure_reroute", i, previous_gate=previous_gate, gate=target)

    def _retarget(self, agent, i, zone, target):
        journey, stage = self._journey(zone, target)
        self.sim.switch_agent_journey(agent, journey, stage)
        self.targets[i] = target

    def _read_display(self, agent, line):
        display = self.display_at.get(line)
        if not display:
            return
        i = self.active[agent]
        target = self.messages.get(display["id"])
        if not target or target in self.closed or target == self.targets[i]:
            return
        key = i, display["id"], target
        if key in self.seen:
            return
        self.seen.add(key)
        self.exposed.add(i)
        obey = bool(self.follow[i])
        self._event("display", i, display=display["id"], previous_gate=self.targets[i], gate=target, followed=obey)
        if obey:
            self.followed.add(i)
            self.route_reason[i] = 2
            self._retarget(agent, i, display["zone"], target)

    def _observe(self):
        agents = [(a.id, a.position) for a in self.sim.agents()]
        if agents:
            ids, positions = zip(*agents)
            xy = np.asarray(positions)
            before = np.asarray([self.previous[a] for a in ids])
            for row, line, forward in self.layout.observe(before, xy, ids):
                if forward:
                    self._read_display(ids[row], self.layout.line_ids[line])
            self.previous = dict(agents)
        else:
            self.previous = {}
        for agent in self.sim.removed_agents():
            i = self.active.pop(agent)
            position = self.previous.pop(agent)
            self.zones[i] = -1
            gate = self.targets[i]
            if not self.layout.exits[gate].covers(Point(position)):
                raise RuntimeError(f"Spectator {i} left outside assigned exit {gate}")
            self.gate_totals[gate] += 1
            self.exit_times.append(round(self.tick * self.DT, 1))
            self._event("exit", i, gate=gate, xy=position)

    def step(self, dt=1.0):
        steps = round(dt / self.DT)
        if steps < 1 or not math.isclose(steps * self.DT, dt):
            raise ValueError("Step duration must be a positive multiple of the simulation timestep")
        for _ in range(steps):
            if len(self.closed) == len(self.v.gates):
                self.tick += 1
                continue
            self._release()
            self.sim.iterate()
            self.tick += 1
            self._observe()
        if self.previous:
            people = [self.active[a] for a in self.previous]
            self.zones[people] = self.layout.locate(list(self.previous.values()))
            self._avoid_closed_gates()
        self.t = round(self.tick * self.DT, 1)

    def true_counts(self):
        counts = np.bincount(self.zones[self.zones >= 0], minlength=len(self.v.zone_ids))
        return dict(zip(self.v.zone_ids, counts.tolist()))

    def sensor_batch(self, dropped=()):
        zones = [{"zone_id": z, "count": count} for z, count in self.true_counts().items()
                 if self.v.zones[z]["monitored"] and z not in dropped]
        if self.camera_noise_sd:
            for reading in zones:
                factor = self.sensor_rng.normal(1, self.camera_noise_sd)
                reading["count"] = max(0, round(reading["count"] * factor))
        lines = self.layout.line_batch()
        if self.line_detection < 1:
            for reading in lines:
                for direction in ("forward", "backward"):
                    reading[direction] = int(self.sensor_rng.binomial(reading[direction], self.line_detection))
        return zones, lines

    def drain_events(self):
        events, self.events = self.events, []
        return events

    def exited(self):
        return len(self.exit_times)

    def summary(self):
        def time_at(fraction):
            rank = math.ceil(fraction * self.n)
            return self.exit_times[rank - 1] if self.exited() >= rank else None

        return {"people": self.n, "exited": self.exited(), "t50_s": time_at(0.5), "t90_s": time_at(0.9),
                "t100_s": time_at(1), "guided": len(self.exposed), "followed": len(self.followed),
                "true_compliance": len(self.followed) / len(self.exposed) if self.exposed else None,
                "exits_by_gate": {g: self.gate_totals[g] for g in self.v.gates},
                "jupedsim_version": jps.__version__, "step_s": self.DT,
                "manifest_version": self.v.manifest["manifest_version"],
                "source_sha256": self.v.manifest["source"]["source_sha256"]}

