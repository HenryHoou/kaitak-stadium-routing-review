from pathlib import Path

from . import __file__ as package_init


def asset_root(primary, alternate):
    """Use one course bundle for geometry, demand and the dashboard additions."""
    for directory in (primary, alternate):
        if ((directory / 'data/demand/prepared.sqlite').is_file()
                and (directory / 'data/model/Arrival-event-north_end-area-atlas.json').is_file()
                and (directory / 'm5_dashboard/public/assembly/direct-pitch/Model-additions-north_end.json').is_file()):
            return directory
    return primary


# The compatibility package has its own __init__ but loads these same modules.
REPOSITORY = Path(__file__).resolve().parents[1]
RUN_ROOT = Path(package_init).resolve().parents[1]
COURSE = REPOSITORY / 'contributions' / 'zhuoshi'
ROOT = asset_root(RUN_ROOT, COURSE if RUN_ROOT == REPOSITORY else REPOSITORY)
MODEL = ROOT / 'data' / 'model'
DEMAND = ROOT / 'data' / 'demand' / 'prepared.sqlite'
OUT = RUN_ROOT / 'runs' / 'sim-review'
CACHE = OUT / 'cache-continuous'
