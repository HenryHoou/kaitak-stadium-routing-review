"""Generate the two model boundary readouts shown alongside a course replay."""
import argparse
import json
from pathlib import Path
from tempfile import NamedTemporaryFile

from .stadium_boundary import load_precinct_boundary, load_stadium_boundary
from .stadium_exit_audit import audit


def dashboard_panel(stadium, precinct):
    if (stadium["people"] != precinct["people"]
            or stadium["graph_registration_sha256"] != precinct["graph_registration_sha256"]
            or stadium["boundary"]["source_sha256"] != precinct["boundary"]["source_sha256"]):
        raise ValueError("Building and precinct counts must use the same population and model.")
    milestones = []
    for report, deadline, label in ((stadium, 900, "Stadium exterior"),
                                    (precinct, 2400, "Contiguous sports park exterior")):
        row = report["deadline"]
        if row["time_s"] != deadline:
            raise ValueError(f"Missing benchmark frame at {deadline} seconds.")
        milestones.append(dict(t_s=deadline, label=label,
                               outside_now=row["admitted_currently_outside"],
                               observed_first_exits=row["observed_boundary_exits"]))
    return dict(schema=1, people=stadium["people"], milestones=milestones)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("recording_directory", type=Path)
    parser.add_argument("--write-panel", action="store_true",
                        help="Save boundary-milestones.json beside the replay for the dashboard.")
    args = parser.parse_args()
    stadium = audit(args.recording_directory, load_stadium_boundary(), 900, 80)
    precinct = audit(args.recording_directory, load_precinct_boundary(), 2400, 100)
    contents = json.dumps(dashboard_panel(stadium, precinct), allow_nan=False, indent=2)
    if args.write_panel:
        with NamedTemporaryFile(mode="w", encoding="utf-8", dir=args.recording_directory,
                                delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(contents + "\n")
        try:
            temporary.replace(args.recording_directory / "boundary-milestones.json")
        finally:
            temporary.unlink(missing_ok=True)
    print(contents)


if __name__ == "__main__":
    main()
