from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MODEL = ROOT / 'data' / 'model'
DEMAND = ROOT / 'data' / 'demand' / 'prepared.sqlite'
OUT = ROOT / 'runs' / 'sim-review'
CACHE = OUT / 'cache-continuous'
