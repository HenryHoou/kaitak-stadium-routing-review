"""Read-only complete 3D arrival replay, independent of M2 live twin state."""
import base64
import hashlib
import json
import os
import sqlite3
import zlib
from contextlib import closing
from pathlib import Path
from zipfile import BadZipFile
import numpy as np
from fastapi import APIRouter,HTTPException,Query

PACKAGE_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_ROOT = PACKAGE_ROOT.parent / 'zhuoshi-runs' / 'assembly-arrivals'
ROOT=Path(os.environ.get('KAITAK_ARRIVAL_RUNS',DEFAULT_ROOT))
router=APIRouter(prefix='/api/assembly-arrivals')


def catalogue():
    paths=set(ROOT.rglob('arrival-replay.sqlite'))
    if ROOT == DEFAULT_ROOT:
        for base in (PACKAGE_ROOT, PACKAGE_ROOT.parents[1]):
            for directory in (base / 'recordings', base / 'runs' / 'assembly-arrivals'):
                paths.update(directory.rglob('arrival-replay.sqlite'))
    return {hashlib.sha256(str(p.resolve()).encode()).hexdigest()[:24]:p for p in paths}


def recording(key):
    p=catalogue().get(key)
    if p is None:raise HTTPException(404,'Arrival recording not found')
    return p


def legacy_relocations(directory, person):
    sidecar = directory / "relocations.npz"
    if not sidecar.is_file():
        return None
    try:
        result = directory / "result.json"
        expected = json.loads(result.read_bytes()).get("assisted_recoveries") if result.is_file() else None
        with np.load(sidecar, allow_pickle=False) as moves:
            ids = moves["person"]
            if ids.ndim != 1 or ids.dtype.kind not in "iu" or (expected is not None and len(ids) != expected):
                return None
            selected = ids == person
            columns = []
            for key in ("time_s", "distance_m", "source", "target"):
                values = moves[key]
                if values.shape != ids.shape:
                    return None
                values = values[selected]
                if not np.all(np.isfinite(values)) or np.any(values < 0):
                    return None
                columns.append(values)
        return [dict(t=float(t), kind="relocation", distance_m=float(d), source=int(s), target=int(k))
                for t,d,s,k in zip(*columns)]
    except (OSError, ValueError, KeyError, BadZipFile):
        return None


def boundary_milestones(directory, people, db, last):
    """An optional sidecar describes model-boundary counts at recorded frames."""
    try:
        report = json.loads((directory / "boundary-milestones.json").read_bytes())
    except (OSError, ValueError, RecursionError):
        return []
    if (last is None or not isinstance(report, dict) or type(report.get("schema")) is not int or report["schema"] != 1
            or type(report.get("people")) is not int or report["people"] != people or people < 1):
        return []
    milestones = report.get("milestones")
    if not isinstance(milestones, list):
        return []
    rows = []
    for row in milestones:
        if not isinstance(row, dict):
            return []
        t, label = row.get("t_s"), row.get("label")
        now, observed = row.get("outside_now"), row.get("observed_first_exits")
        if (type(t) not in (int, float) or not 0 <= t <= last
                or not isinstance(label, str) or not label.strip()
                or type(now) is not int or not 0 <= now <= people
                or type(observed) is not int or not 0 <= observed <= people):
            return []
        if db.execute("SELECT 1 FROM frames WHERE t=?", (float(t),)).fetchone() is None:
            return []
        rows.append(dict(t_s=t, label=label.strip(), outside_now=now, observed_first_exits=observed))
    return sorted(rows, key=lambda row: row["t_s"])


@router.get('')
def list_runs():
    rows=[]
    for key,p in catalogue().items():
        try:
            with closing(sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True)) as db:
                info=json.loads(db.execute('SELECT info FROM meta').fetchone()[0]);last=db.execute('SELECT max(t) FROM frames').fetchone()[0]
                info["boundary_milestones"] = boundary_milestones(p.parent, info.get("people"), db, last)
            if last is None:continue
            result=json.loads((p.parent/'result.json').read_bytes()) if (p.parent/'result.json').exists() else None
            acceptance=json.loads((p.parent/'replay-acceptance.json').read_bytes()) if (p.parent/'replay-acceptance.json').exists() else None
            scenario=json.loads((p.parent/'scenario-audit.json').read_bytes()) if (p.parent/'scenario-audit.json').exists() else {}
            title=f"Section {scenario['section']} to {scenario['station']}" if scenario.get('direction')=='outbound' and scenario.get('section') and scenario.get('station') else p.parent.name
            if scenario.get('closure_references'):
                title+=' 路 restricted facilities'
            info.setdefault('operating_note',scenario.get('operating_note') or (
                f"Restricted scenario: {len(scenario['closure_references'])} facility references disabled; see the scenario audit."
                if scenario.get('closure_references') else 'Facility access and operating directions have not been field-verified.'))
            info.setdefault('departure_policy',scenario.get('departure_policy','global_distance'))
            rows.append(dict(key=key,name=p.parent.name,**info,display_name=title,last_t=last,result=result,replay_acceptance=acceptance))
        except (sqlite3.Error,TypeError,json.JSONDecodeError):continue
    return sorted(rows,key=lambda r:r['name'],reverse=True)


@router.get('/{key}/frame')
def frame(key:str,time_s:float=Query(0.,ge=0)):
    p=recording(key)
    with closing(sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        # A tenth-second runtime endpoint can serialize as 1696.8000000000002.
        # Decimal UI input 1696.8 must still select that same instant.
        row=db.execute('SELECT t,positions,states FROM frames WHERE t<=? ORDER BY t DESC LIMIT 1',(time_s+1e-8,)).fetchone()
        if row is None:raise HTTPException(404,'No frame at this time')
        return dict(t=row[0],encoding='zlib-base64',position_format='little-endian float32 xyz metres; HKPD height',
                    positions=base64.b64encode(row[1]).decode(),states=base64.b64encode(row[2]).decode())


@router.get('/{key}/people/{person}')
def person_history(key:str,person:int):
    p=recording(key)
    with closing(sqlite3.connect(p.resolve().as_uri()+'?mode=ro',uri=True)) as db:
        row=db.execute('SELECT info FROM people WHERE id=?',(person,)).fetchone()
        if row is None:raise HTTPException(404,'Audience identity outside this recording')
        info=json.loads(row[0]);samples=[];indexed_until=-1.
        if db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='history_blocks'").fetchone():
            for first,count,times,positions,states,last in db.execute('SELECT first_person,people,times,positions,states,last_t FROM history_blocks WHERE first_person=? ORDER BY last_t',(person//64*64,)):
                tt=np.frombuffer(times,dtype='<f8');xyz=np.frombuffer(zlib.decompress(positions),dtype='<f4').reshape(-1,count,3)[:,person-first]
                ss=np.frombuffer(zlib.decompress(states),dtype='u1').reshape(-1,count)[:,person-first]
                samples.extend([float(t),*map(float,q),int(s)] for t,q,s in zip(tt,xyz,ss));indexed_until=last
        # Older recordings and the unfinished block of an active run retain
        # their exact full-frame fallback, without truncating any history.
        for t,positions,states in db.execute('SELECT t,positions,states FROM frames WHERE t>? ORDER BY t',(indexed_until,)):
            xyz=np.frombuffer(zlib.decompress(positions),dtype='<f4').reshape(-1,3)[person]
            state=zlib.decompress(states)[person];samples.append([t,*map(float,xyz),state])
        events=[dict(t=t,kind=kind,**json.loads(info)) for t,kind,info in db.execute('SELECT t,kind,info FROM events WHERE person=? ORDER BY t,rowid',(person,))]
        meta=json.loads(db.execute('SELECT info FROM meta').fetchone()[0])
    complete = bool(meta.get("relocation_event_log_complete"))
    if not complete:
        moves = legacy_relocations(p.parent, person)
        if moves is not None:
            events = [e for e in events if e["kind"] != "relocation"] + moves
            events.sort(key=lambda e: e["t"])
            complete = True
    return dict(person=person,**info,samples=samples,events=events,relocation_history_complete=complete)
