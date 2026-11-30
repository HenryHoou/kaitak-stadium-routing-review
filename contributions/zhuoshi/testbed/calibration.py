"""Validate field measurements supplied with M1. Units are explicit in the field names."""
import json
import math

import numpy as np


def read_calibration(venue):
    filename = venue.manifest["files"].get("calibration")
    if not filename:
        return None
    profile = json.loads((venue.out_dir / filename).read_text(encoding="utf-8"))
    if not isinstance(profile.get("source"), str) or not profile["source"].strip():
        raise ValueError("Field calibration requires an observation source")
    if not any(profile.get(key) for key in ("free_speed_m_s","start_delay_s","clear_width_m")):
        raise ValueError("Field calibration contains no measurements")
    for field, allow_zero in (("free_speed_m_s", False), ("start_delay_s", True)):
        if field not in profile:
            continue
        values = profile.get(field)
        if not isinstance(values, list) or not values:
            raise ValueError(f"Empty or malformed observations for {field}")
        for x in values:
            if type(x) not in (float, int) or not math.isfinite(x) or x < 0 or (not allow_zero and x == 0):
                raise ValueError(f"Invalid observation in {field}")
    widths = profile.get("clear_width_m", {})
    if not isinstance(widths, dict):
        raise ValueError("clear_width_m must map M1 line IDs to measured metres")
    for lid, width in widths.items():
        if lid not in venue.lines or type(width) not in (float, int) or not math.isfinite(width) or width <= 0:
            raise ValueError(f"Invalid surveyed line or clear width: {lid}")
    return profile


def sample_measurements(rng, values, n):
    return rng.choice(np.asarray(values, dtype=float), size=n, replace=True)
