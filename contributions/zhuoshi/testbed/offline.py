"""Run one scenario through M2's in-process twin and save reproducible evaluation data."""
import argparse
import hashlib
import json
import time
from contextlib import ExitStack, closing
from importlib.metadata import version
from pathlib import Path

from contracts.schemas import RunControl
from contracts.venue import DEFAULT_LAYOUT, Venue, list_presets, preset_dir
from m2_service.core import TwinSession
from testbed.runner import LocalLink, run_scenario


class RecordingLink(LocalLink):
    def __init__(self, session, stream):
        super().__init__(session)
        self.stream = stream

    def send(self, batch):
        self.batch = batch
        return super().send(batch)

    def evaluate(self, record):
        record = {**record, "zone_counts": self.batch["zone_counts"], "line_counts": self.batch["line_counts"],
                  "actuation": self.s.actuation(), "guidance": [g for g in self.s.guidance.values()
                  if self.s.t in (g["created_t_s"], g["decided_t_s"])]}
        self.stream.write(json.dumps(record) + "\n")
        self.stream.flush()


def record_run(cfg, venue, directory):
    directory.mkdir(parents=True, exist_ok=False)
    (directory / "config.json").write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
    session = TwinSession.from_config(venue, directory.name, cfg)
    started = time.perf_counter()
    with ExitStack() as stack:
        stream = stack.enter_context((directory / "observations.jsonl").open("w", encoding="utf-8"))
        replay = None
        if cfg.backend == "jupedsim":
            from testbed.replay import ReplayWriter
            replay = stack.enter_context(closing(ReplayWriter(directory / "replay.sqlite", directory.name, cfg, venue)))
        result = run_scenario(cfg, RecordingLink(session, stream), directory.name, venue, replay=replay)
    result["elapsed_wall_s"] = round(time.perf_counter() - started, 2)
    result["packages"] = {name: version(name) for name in ("jupedsim", "numpy", "shapely", "pydantic")}
    files = venue.manifest["files"]
    inputs = ["venue_manifest.json", *(files[k] for k in ("walkable", "spawn", "lines", "graph",
              "testbed_spawn", "testbed_lines", "calibration") if k in files)]
    result["input_sha256"] = {name: hashlib.sha256((venue.out_dir / name).read_bytes()).hexdigest() for name in inputs}
    (directory / "result.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path, help="New directory for this run")
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--venue", type=Path)
    group.add_argument("--layout", choices=list_presets(), default=DEFAULT_LAYOUT)
    parser.add_argument("--seed", type=int, default=1)
    parser.add_argument("--p", type=float, default=0.5)
    parser.add_argument("--approval", choices=["auto", "none"], default="auto")
    parser.add_argument("--guidance-policy", choices=["balanced", "protect_connectors"], default="balanced")
    parser.add_argument("--close-gate", help="M1 gate zone ID (default: leave all gates open)")
    parser.add_argument("--close-at", type=float, default=120)
    parser.add_argument("--max-duration-s", type=int, default=3600)
    parser.add_argument("--camera-noise-sd", type=float, default=0)
    parser.add_argument("--line-detection", type=float, default=1)
    args = parser.parse_args()
    venue = Venue(args.venue or preset_dir(args.layout))
    cfg = RunControl(layout=venue.manifest.get("stage", {}).get("preset_id", DEFAULT_LAYOUT), backend="jupedsim", launch=False, seed=args.seed, p_follow=args.p, approval=args.approval,
                     close_gate=args.close_gate, close_at_s=args.close_at,
                     guidance_policy=args.guidance_policy,
                     max_duration_s=args.max_duration_s,
                     camera_noise_sd=args.camera_noise_sd, line_detection=args.line_detection)
    print(json.dumps(record_run(cfg, venue, args.out), indent=2))

