"""Paired roadmap criteria. Lower T90 and fewer over-limit zone-seconds are both required."""
from contracts.schemas import FRUIN_F


def compare_runs(guided, baseline, venue):
    smallest_zone = min(venue.area[z] for z in venue.zone_ids if venue.is_walking(z))
    def congestion_final(run):
        # Once the entire remaining population fits below the limit in the smallest
        # walking zone, future steps cannot add any more over-limit zone-seconds.
        return run["completed"] or run["people"] - run["exited"] <= FRUIN_F * smallest_zone
    if guided["seed"] != baseline["seed"] or guided["people"] != baseline["people"]:
        raise ValueError("Comparison requires matched populations and seeds")
    t_delta = t_better = None
    g, b = guided["t90_s"], baseline["t90_s"]
    if g is not None and b is not None:
        t_delta = round(g-b, 2)
        t_better = t_delta < 0
    elif b is not None and guided["sim_time_s"] >= b:
        t_better = False  # Still below 90% after the baseline's observed T90.
    elif g is not None and baseline["sim_time_s"] >= g:
        t_better = True
    observed = guided["over_threshold_zone_seconds"] - baseline["over_threshold_zone_seconds"]
    z_delta = z_better = None
    if congestion_final(guided) and congestion_final(baseline):
        z_delta, z_better = observed, observed < 0
    elif congestion_final(baseline) and observed >= 0:
        z_better = False
    elif congestion_final(guided) and observed < 0:
        z_better = True
    passed = False if False in (t_better,z_better) else (True if t_better and z_better else None)
    return {"seed":guided["seed"], "t90_change_s":t_delta, "over_limit_change_zone_s":z_delta,
            "t90_improved":t_better, "congestion_improved":z_better,
            "observed_over_limit_change_zone_s":observed,
            "simulated_until_s":[baseline["sim_time_s"], guided["sim_time_s"]], "passed":passed}


def all_seeds(pairs):
    if any(p["passed"] is False for p in pairs):
        return False
    if not pairs or any(p["passed"] is None for p in pairs):
        return None
    return True
