"""Write full-population frames in the team's existing 3D replay format."""
import hashlib
import json
import sqlite3
import zlib
from pathlib import Path

import numpy as np

from .final_build import ENDPOINTS, MODEL, OUT

REPLAY = OUT.parent / 'assembly-arrivals' / 'north-adaptive-45000'


def source_hashes():
    directory=Path(__file__).parent
    return {name:hashlib.sha256((directory/name).read_bytes()).hexdigest()
            for name in ('run_final.py','route_choice.py','flow_model.py','connect.py','final_build.py')}


def relocation_events(moves):
    """Encode the same zero-based identities, nodes and metres as relocations.npz."""
    for person, t, source, target, distance_m in moves:
        yield (int(person), float(t), "relocation",
               json.dumps(dict(source=int(source), target=int(target), distance_m=float(distance_m))))


class Recording:
    def __init__(self, people, destinations, atlas, directory=REPLAY, metadata=None):
        self.directory = directory
        directory.mkdir(exist_ok=True, parents=True)
        self.tmp = directory / 'recording.new'
        self.tmp.unlink(missing_ok=True)
        self.db = sqlite3.connect(self.tmp)
        self.db.executescript("""
            CREATE TABLE meta(info TEXT);
            CREATE TABLE people(id INTEGER PRIMARY KEY, info TEXT);
            CREATE TABLE events(person INTEGER, t REAL, kind TEXT, info TEXT);
            CREATE INDEX person_events ON events(person);
            CREATE TABLE frames(t REAL PRIMARY KEY, positions BLOB, states BLOB);
        """)
        path = MODEL/'Arrival-event-north_end-area-atlas.json'
        meta = dict(people=len(people), layout='north_end', direction='outbound',
                    departure_policy='local_exit_first', frame_interval_s=10, movement_source_sha256=source_hashes(),
                    terminal_label='at transport destinations', vertical_datum_m=atlas['vertical_datum_m'],
                    model_units_per_metre=atlas['model_units_per_metre'],atlas_sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
                    operating_note='Spectators choose a local aisle and can reconsider at the two station approaches. Preferences and visibility are scenario assumptions.')
        meta.update(metadata or {})
        self.db.execute('INSERT INTO meta VALUES (?)', (json.dumps(meta),))
        self.db.executemany('INSERT INTO people VALUES (?,?)', (
            (i,json.dumps(dict(p,origin=p['seat_id'],origin_label=p['seat_id'],destination_label=ENDPOINTS[e][0])))
            for i,(p,e) in enumerate(zip(people,destinations))))
        self.last = -1
        self.unreachable = None

    def set_unreachable(self, mask):
        self.unreachable = np.asarray(mask, dtype=bool)
        self.db.executemany("UPDATE people SET info=json_set(info,'$.route_status','unreachable') WHERE id=?",
                            ((int(i),) for i in np.flatnonzero(self.unreachable)))

    def frame(self, t, xyz, release, done):
        if self.last == t:return
        state = np.where(np.isfinite(done),3,release<=t).astype('u1')
        if self.unreachable is not None:
            state[self.unreachable] = 4
        self.db.execute('INSERT INTO frames VALUES (?,?,?)', (float(t),zlib.compress(xyz.astype('<f4').tobytes(),1),zlib.compress(state.tobytes(),1)))
        self.last=t

    def finish(self, log, events, admitted):
        self.db.executemany("UPDATE people SET info=json_set(info,'$.admitted_s',?) WHERE id=?",
                            ((float(t) if np.isfinite(t) else None,i) for i,t in enumerate(admitted)))
        self.db.executemany('INSERT INTO events VALUES (?,?,?,?)',events)
        self.db.commit()
        self.db.close()
        (self.directory/'result.json').write_text(json.dumps(dict(all_arrived=log['arrived']==log['people'],summary=log,
            assisted_recoveries=log.get('relocations',0))))
        (self.directory/'replay-acceptance.json').unlink(missing_ok=True)
        (self.directory/'boundary-milestones.json').unlink(missing_ok=True)
        self.tmp.replace(self.directory/'arrival-replay.sqlite')
