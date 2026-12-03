"""Keep the original course entry point using the simulator at repository root."""
from pathlib import Path

__path__ = [str(Path(__file__).resolve().parents[3] / "sim_review")]
