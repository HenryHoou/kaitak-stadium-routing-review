"""Read-only catalogue of recorded simulator runs, independent of the twin state."""
import hashlib
import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

from fastapi import APIRouter, HTTPException

from testbed.replay import LIBRARY, read_person

router = APIRouter(prefix="/api/replays")


def catalogue():
    experiments = Path(os.environ.get("KAITAK_EXPERIMENT_DIR", Path(__file__).resolve().parents[1]/"testbed/results-jupedsim"))
    paths = [*LIBRARY.glob("*.sqlite"), *experiments.rglob("replay.sqlite")]
    return {hashlib.sha256(str(path.resolve()).encode()).hexdigest()[:24]: path for path in paths}


@router.get("")
def list_replays():
    rows = []
    for key, path in catalogue().items():
        try:
            with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
                info = db.execute("SELECT info FROM meta").fetchone()
                last = db.execute("SELECT max(t) FROM frames").fetchone()[0]
        except sqlite3.OperationalError:
            continue  # A newly started recording can still be creating its tables.
        if info and last is not None:
            rows.append({"key": key, **json.loads(info[0]), "last_t": last})
    return sorted(rows, key=lambda r: r["run_id"], reverse=True)


@router.get("/{key}/people/{person}")
def spectator(key: str, person: int):
    path = catalogue().get(key)
    if path is None:
        raise HTTPException(404, "Recording not found")
    try:
        return read_person(path, person)
    except IndexError as error:
        raise HTTPException(404, str(error)) from error
