import json
from pathlib import Path
import subprocess
import sys

from sim_review.paths import asset_root


def test_root_and_course_entry_points_share_code_with_separate_output_directories():
    repository = Path(__file__).resolve().parents[1]
    for base in (repository, repository / "contributions/zhuoshi"):
        program = ("from sim_review import paths; import json; "
                   "print(json.dumps([str(paths.OUT), paths.__file__]))")
        result = subprocess.run([sys.executable, "-c", program], cwd=base,
                                check=True, text=True, capture_output=True)
        out, source = map(Path, json.loads(result.stdout))
        assert out == base / "runs/sim-review"
        assert source == repository / "sim_review/paths.py"


def test_root_and_legacy_course_assets_are_selected_as_complete_bundles(tmp_path):
    root = tmp_path
    legacy = root / "contributions/zhuoshi"
    required = ("data/demand/prepared.sqlite", "data/model/Arrival-event-north_end-area-atlas.json",
                "m5_dashboard/public/assembly/direct-pitch/Model-additions-north_end.json")
    for name in required:
        path = legacy / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    assert asset_root(root, legacy) == legacy
    for name in required:
        assert asset_root(root, legacy) == legacy
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    assert asset_root(root, legacy) == root
    assert asset_root(legacy, root) == legacy
