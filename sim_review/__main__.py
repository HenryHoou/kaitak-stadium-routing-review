"""Run the recorded north-stage experiment using the packaged graph and demand."""
import argparse
from numba import set_num_threads, config
from .paths import CACHE, DEMAND
from .run_final import main
from .destinations import verify_registration

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--minutes", type=int, default=60)
    parser.add_argument("--relocation", choices=("on", "off"), default="on",
                        help="Enable or disable assisted relocation under the same departure schedule.")
    parser.add_argument("--departure", choices=("waves", "at-end", "prepared"), default="waves",
                        help="Use twenty staggered waves, eligibility at event end, or individual course demand times.")
    parser.add_argument("--routing", choices=("dynamic", "static"), default="dynamic",
                        help="Use congestion-aware dynamic shortest-path updates or static free-flow routing.")
    args = parser.parse_args()
    if args.minutes <= 0:
        parser.error("Choose a positive number of minutes.")
    if not DEMAND.is_file():
        parser.error("Extract course-data.zip into the directory containing this README.")
    if not (CACHE / "remaining-time.npy").is_file():
        parser.error("Build the shared walking graph with: python -m sim_review.final_build all")
    try:
        verify_registration(CACHE)
    except ValueError as error:
        parser.error(str(error))
    set_num_threads(min(8, config.NUMBA_NUM_THREADS))
    main(adaptive=True, quick_seconds=args.minutes * 60, metered=True, steer=True,
         assisted=True, record_assisted=True, relocation_enabled=args.relocation == "on",
         departure=args.departure, dynamic_routing=args.routing == "dynamic")
