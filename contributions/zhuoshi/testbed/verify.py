"""Reproducible JuPedSim component checks based on NIST TN 1822, section 3.1."""
import argparse
import json
from pathlib import Path

import jupedsim as jps
import shapely
from shapely.geometry import Point, box

from testbed.microscopic import JuPedSimTestbed


def simulation(geometry):
    return jps.Simulation(model=jps.CollisionFreeSpeedModel(), geometry=geometry, dt=JuPedSimTestbed.DT)


def exit_journey(sim, polygon):
    stage = sim.add_exit_stage(polygon)
    return sim.add_journey(jps.JourneyDescription([stage])), stage


def person(sim, xy, route, speed=1.0):
    return sim.add_agent(jps.CollisionFreeSpeedModelAgentParameters(
        position=xy, desired_speed=speed, journey_id=route[0], stage_id=route[1]))


def corridor():
    # Measure between two planes 40 m apart, away from the starting/end walls.
    sim = simulation(box(-1, -1, 42, 1))
    route = exit_journey(sim, box(40.8, -0.5, 41.5, 0.5))
    agent = person(sim, (0, 0), route)
    for _ in range(500):
        sim.iterate()
        if sim.agent(agent).position[0] >= 40 - 1e-8:
            break
    measured = sim.elapsed_time()
    return {"case": "Verif.2.1", "expected_s": 40, "measured_s": round(measured, 3),
            "tolerance_s": sim.delta_time(), "passed": abs(measured - 40) <= sim.delta_time() + 1e-8}


def observed_exits(sim, exits, timeout=180):
    """Use measured final positions to identify the exit, independently of assigned journey."""
    result = {}
    for _ in range(round(timeout / sim.delta_time())):
        sim.iterate()
        removed = set(sim.removed_agents())
        for agent in sim.agents():
            if agent.id in removed:
                result[agent.id], = [name for name, area in exits.items() if area.covers(Point(agent.position))]
        if not sim.agent_count():
            return result
    return result


def allocation():
    # Figure 8: twelve rooms, a one-metre corridor, 0.9 m doors and a separate main exit passage.
    parts = [box(0, 0, 19, 1), box(6, 0.5, 7, 7)]
    spawns = []
    for index in range(12):
        col = index % 6
        left = 3 * col + (1 if index == 2 else 0)
        right = 3 * (col + 1)
        x = (left + right) / 2
        if index < 6:
            parts.extend([box(left + 0.025, 1.05, right - 0.025, 6.05), box(x - 0.45, 0.95, x + 0.45, 1.10)])
            y = 4
        else:
            parts.extend([box(left + 0.025, -5.05, right - 0.025, -0.05), box(x - 0.45, -0.10, x + 0.45, 0.05)])
            y = -3
        gate = "main" if index + 1 in (1, 2, 3, 4, 7, 8, 9, 10) else "secondary"
        for offset in ([0] if index == 2 else [-0.4, 0.4]):
            spawns.append(((x + offset, y), gate))
    sim = simulation(shapely.union_all(parts))
    exits = {"main": box(6.1, 6.3, 6.9, 6.8), "secondary": box(18.2, 0.1, 18.8, 0.9)}
    routes = {g: exit_journey(sim, p) for g, p in exits.items()}
    expected = {person(sim, xy, routes[gate], 1.0 + 0.05 * (i % 6)): gate
                for i, (xy, gate) in enumerate(spawns)}
    actual = observed_exits(sim, exits)
    return {"case": "Verif.3.1", "people": len(expected), "correct_exits": sum(actual.get(k) == v for k, v in expected.items()),
            "passed": actual == expected}


def dynamic_exit():
    # Figure 11: left and right openings in the long walls of a 10 x 15 m room.
    room = box(0, 0, 10, 15)
    sim = simulation(shapely.union_all([room, box(-1.5, 12.5, 0.1, 13.5), box(9.9, 12.5, 11.5, 13.5)]))
    exits = {"left": box(-1.4, 12.6, -0.6, 13.4), "right": box(10.6, 12.6, 11.4, 13.4)}
    left, right = [exit_journey(sim, area) for area in exits.values()]
    agent = person(sim, (5, 1), left)
    sim.iterate(round(1 / sim.delta_time()))
    sim.switch_agent_journey(agent, *right)
    actual = observed_exits(sim, exits)
    return {"case": "Verif.4.1", "closed_at_s": 1, "expected": "right", "observed": actual.get(agent),
            "passed": actual.get(agent) == "right"}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    checks = [corridor(), allocation(), dynamic_exit()]
    report = json.dumps({"engine": jps.__version__, "checks": checks}, indent=2)
    if args.out:
        args.out.write_text(report, encoding="utf-8")
    print(report)
    raise SystemExit(0 if all(c["passed"] for c in checks) else 1)

