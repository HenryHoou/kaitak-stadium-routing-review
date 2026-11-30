"""Persistent sampled JuPedSim positions. Readers fetch one spectator across a run."""
import base64
import json
import os
import sqlite3
import struct
from contextlib import closing
from pathlib import Path

ROW = struct.Struct("<ffBB")
LIBRARY = Path(os.environ.get("KAITAK_REPLAY_DIR", Path(__file__).resolve().parent / "replays"))


class ReplayWriter:
    def __init__(self, path, run_id, cfg, venue):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch(exist_ok=False)
        # Offline writers are single-owner. M2 serializes access with its run lock,
        # including when the ASGI host dispatches requests on different threads.
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE meta(info TEXT NOT NULL);
            CREATE TABLE frames(t REAL PRIMARY KEY, positions BLOB NOT NULL);
            CREATE TABLE events(person INTEGER, payload TEXT);
            CREATE INDEX person_events ON events(person);
        """)
        self.info = {"run_id": run_id, "config": cfg.model_dump(), "people": venue.manifest["scope"]["capacity"],
                     "gates": venue.gates, "venue_hash": venue.manifest["source"]["source_sha256"]}
        with self.db:
            self.db.execute("INSERT INTO meta VALUES (?)", (json.dumps(self.info),))

    def append(self, frame, events):
        rows = base64.b64decode(frame["rows"], validate=True)
        if len(rows) != ROW.size * self.info["people"] or frame["gates"] != self.info["gates"]:
            raise ValueError("Replay frame does not match the initial spectator and gate order")
        with self.db:
            previous = self.db.execute("SELECT positions FROM frames WHERE t=?", (frame["t"],)).fetchone()
            if previous:
                if previous[0] != rows:
                    raise ValueError("Conflicting replay samples at the same timestamp")
                return
            self.db.execute("INSERT INTO frames VALUES (?,?)", (frame["t"], rows))
            self.db.executemany("INSERT INTO events VALUES (?,?)",
                                ((e["person"], json.dumps(e)) for e in events))

    def close(self):
        self.db.close()


def read_person(path, person):
    with closing(sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.execute("BEGIN")
        info = json.loads(db.execute("SELECT info FROM meta").fetchone()[0])
        if not 1 <= person <= info["people"]:
            raise IndexError("Spectator ID is outside this run")
        events = [json.loads(row[0]) for row in db.execute(
            "SELECT payload FROM events WHERE person=? ORDER BY rowid", (person-1,))]
        end = next((e for e in events if e["type"] == "exit"), None)
        samples = []
        for t, data in db.execute("SELECT t, substr(positions, ?, ?) FROM frames ORDER BY t",
                                  ((person-1)*ROW.size+1, ROW.size)):
            if end and t >= end["t_s"]:
                break
            samples.append([t, *ROW.unpack(data)])
        # Include the physical exit at the actual crossing time. Packed rows after exit
        # contain the original seat as a placeholder.
        if end:
            samples.append([end["t_s"], *end["xy"], 4, info["gates"].index(end["gate"])])
        release = next((e for e in events if e["type"] == "release"), None)
        if release and samples:
            # Release may fall between reports, while the preceding sample is still seated.
            gate = samples[0][4]
            samples = [s for s in samples if s[0] != release["t_s"]]
            samples.append([release["t_s"], *release["xy"], 1, gate])
            samples.sort(key=lambda s: s[0])
        return {**info, "person": person, "samples": samples, "events": events}
