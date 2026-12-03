"""M2: data service of the indoor twin (roadmap v7.5 section 4).

FastAPI + MongoDB + WebSocket. Receives reading batches, validates them against the M1 manifest, stores
them, runs M3 and M4 on each batch, publishes the state, and carries approvals back to the venue/testbed.

  docker compose up -d
  .venv/bin/uvicorn m2_service.app:app --port 8010
"""
import asyncio
import json
import os
import subprocess
import sys
import time
from importlib.util import find_spec
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import numpy as np
from fastapi import FastAPI, HTTPException, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pymongo import AsyncMongoClient
from pymongo.errors import DuplicateKeyError

from contracts.schemas import CONTRACT_VERSION, FORECAST_HORIZON_S, FRUIN_F, REPORT_INTERVAL_S, STALE_AFTER_S, Decision, FacilityStatus, ReadingBatch, RunControl
from contracts.venue import DEFAULT_LAYOUT, M1_OUT, Venue, list_presets, preset_dir
from m2_service.core import Rejected, TwinSession
from m2_service.replays import router as replays
from m2_service.arrival_replays import router as arrival_replays
from sim_review.paths import ROOT as COURSE_ASSETS
from testbed.replay import LIBRARY, ReplayWriter

ROOT = Path(__file__).resolve().parent.parent
MONGO_URL = os.environ.get("KAITAK_MONGO_URL", "mongodb://127.0.0.1:27027")
DB_NAME = os.environ.get("KAITAK_MONGO_DB", "kaitak_stadium_twin")
API_URL = os.environ.get("KAITAK_API_URL", "http://127.0.0.1:8010")
DIST = ROOT / "m5_dashboard" / "dist"


class Hub:
    def __init__(self):
        self.venue = Venue()
        self.venues = {}
        self.session = None
        self.run = None
        self.proc = None
        self.sockets = set()
        self.latency = []
        self.lock = asyncio.Lock()
        self.replay = None

    def get_venue(self, layout):
        """Venue of a built stage preset (m1_venue/out/presets/<id>), loaded once. None if it is not built."""
        if layout == layout_of(self.venue):
            return self.venue
        if layout not in self.venues:
            if layout not in list_presets():
                return None
            self.venues[layout] = Venue(preset_dir(layout))
        return self.venues[layout]

    async def publish(self, kind, data):
        msg = json.dumps({"type": kind, "data": data})
        for ws in list(self.sockets):
            try:
                await ws.send_text(msg)
            except Exception:
                self.sockets.discard(ws)


hub = Hub()
db = None


def now():
    return datetime.now(timezone.utc).astimezone().isoformat(timespec="milliseconds")


def clean(doc):
    if doc:
        doc.pop("_id", None)
    return doc


@asynccontextmanager
async def lifespan(app):
    global db
    client = AsyncMongoClient(MONGO_URL, serverSelectionTimeoutMS=3000)
    db = client[DB_NAME]
    await db.readings.create_index([("run_id", 1), ("seq", 1)], unique=True)
    await db.states.create_index([("run_id", 1), ("seq", 1)], unique=True)
    await db.evaluations.create_index([("run_id", 1), ("seq", 1)])
    await db.guidance.create_index([("run_id", 1), ("version", 1)])
    m = hub.venue.manifest
    await db.venue.replace_one({"_id": "current"}, {"_id": "current", "loaded_at": now(), **m}, upsert=True)
    await db.runs.update_many({"status": "running"}, {"$set": {"status": "interrupted", "ended_at": now()}})
    yield
    if hub.proc and hub.proc.poll() is None:
        hub.proc.terminate()
    if hub.replay:
        hub.replay.close()
        hub.replay = None
    await client.close()


app = FastAPI(title="Kai Tak Stadium Twin 路 M2", version=CONTRACT_VERSION, lifespan=lifespan)
app.include_router(replays)
app.include_router(arrival_replays)


# ---------------------------------------------------------------------------------------- venue (M1)
def layout_of(v):
    return v.manifest.get("stage", {}).get("preset_id", DEFAULT_LAYOUT)


@app.get("/api/health")
async def health():
    await db.command("ping")
    return {"ok": True, "contract": CONTRACT_VERSION, "manifest": hub.venue.manifest["manifest_version"],
            "manifest_status": hub.venue.manifest["status"], "layout": layout_of(hub.venue),
            "run": hub.run and hub.run["run_id"], "clients": len(hub.sockets)}


@app.get("/api/venue")
async def venue(layout: str | None = None):
    """Manifest of a stage preset. Without `layout`: the preset of the current or last run. `asset_base` is where its
    zones, lines, displays and spawn files are served; the mesh and seats are shared by every preset."""
    v = hub.venue if layout is None else hub.get_venue(layout)
    if v is None:
        raise HTTPException(404, f"no stage preset {layout!r}; built: {list_presets()}")
    lay = layout_of(v)
    return {**v.manifest, "layout": lay, "asset_base": "/m1" if lay == DEFAULT_LAYOUT else f"/m1/presets/{lay}",
            "constants": {"fruin_f": FRUIN_F, "report_interval_s": REPORT_INTERVAL_S,
                          "stale_after_s": STALE_AFTER_S, "forecast_horizon_s": FORECAST_HORIZON_S}}


@app.get("/api/layouts")
async def layouts():
    """Built stage presets, default first, with what the scenario panel needs to show and preselect."""
    out = []
    for lay in list_presets():
        m = hub.get_venue(lay).manifest
        st = m.get("stage", {})
        out.append({"preset_id": lay, "label_en": st.get("label_en", lay), "label_zh": st.get("label_zh", lay),
                    "mode": st.get("mode", "original"), "status": st.get("status", m["status"]), "capacity": m["scope"]["capacity"],
                    "closed_seating": sorted(z for z, x in m["zones"].items() if x.get("closed_for_concert")),
                    "recommended_close_gate": st.get("recommended_close_gate"), "current": lay == layout_of(hub.venue)})
    return out


# ---------------------------------------------------------------------------------------- runs
async def store_guidance(g):
    await db.guidance.replace_one({"id": g["id"]}, g, upsert=True)
    await hub.publish("guidance", g)


async def end_run(status):
    run, hub.run = hub.run, None
    if hub.proc and hub.proc.poll() is None:
        hub.proc.terminate()
    hub.proc = None
    if hub.replay:
        hub.replay.close()
        hub.replay = None
    if run and run["status"] == "running":
        if hub.session:
            withdrawn = hub.session.supersede_pending("rule:run-ended")
            if withdrawn:
                await store_guidance(withdrawn)
        run["status"], run["ended_at"] = status, now()
        await db.runs.update_one({"run_id": run["run_id"]}, {"$set": {"status": status, "ended_at": run["ended_at"]}})
        await hub.publish("run", run)


@app.post("/api/runs")
async def start_run(cfg: RunControl):
    if cfg.launch and cfg.backend == "jupedsim" and find_spec("jupedsim") is None:
        raise HTTPException(422, "Install requirements-jupedsim.txt in the M2 Python environment")
    venue = hub.get_venue(cfg.layout)
    if venue is None:
        raise HTTPException(422, "Unknown stage layout")
    if cfg.close_gate and cfg.close_gate not in venue.gates:
        raise HTTPException(422, f"{cfg.close_gate} is not a gate in the manifest")
    async with hub.lock:
        await end_run("stopped")
        run_id = "run-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        hub.venue = venue
        hub.session = TwinSession.from_config(hub.venue, run_id, cfg)
        hub.latency = []
        hub.run = {"run_id": run_id, "status": "running", "started_at": now(), "ended_at": None, "config": cfg.model_dump(), "layout": cfg.layout,
                   "manifest_version": hub.venue.manifest["manifest_version"], "manifest_sha": hub.venue.manifest["source"]["source_sha256"][:16],
                   "contract": CONTRACT_VERSION, "result": None}
        await db.runs.insert_one(dict(hub.run))
        if cfg.launch:
            hub.proc = subprocess.Popen([sys.executable, "-m", "testbed.run", "--api", API_URL, "--run-id", run_id,
                                         "--config", cfg.model_dump_json()], cwd=ROOT)
        await hub.publish("run", hub.run)
        return hub.run


@app.post("/api/runs/{run_id}/stop")
async def stop_run(run_id: str):
    async with hub.lock:
        if hub.run and hub.run["run_id"] == run_id:
            await end_run("stopped")
    return clean(await db.runs.find_one({"run_id": run_id}))


@app.get("/api/runs")
async def list_runs(limit: int = 20):
    return [clean(r) async for r in db.runs.find().sort("started_at", -1).limit(limit)]


@app.get("/api/runs/{run_id}")
async def get_run(run_id: str):
    r = clean(await db.runs.find_one({"run_id": run_id}))
    if not r:
        raise HTTPException(404, "unknown run")
    return r


def active(run_id=None):
    if not hub.run or hub.run["status"] != "running":
        raise HTTPException(409, "no active run")
    if run_id is not None and hub.run["run_id"] != run_id:
        raise HTTPException(409, f"run {run_id} is not the active run")
    return hub.session


# ---------------------------------------------------------------------------------------- readings in, state out
@app.post("/api/readings")
async def readings(batch: ReadingBatch):
    async with hub.lock:
        s = active(batch.run_id)
        received = time.time()
        try:
            state, events = s.ingest(batch)
        except Rejected as e:
            await db.rejects.insert_one({"run_id": batch.run_id, "seq": batch.seq, "received_at": now(), "reason": str(e)})
            raise HTTPException(422, str(e))
        try:
            await db.readings.insert_one({**batch.model_dump(), "received_at": now()})
        except DuplicateKeyError:
            raise HTTPException(409, "batch already stored")
        for g in events:
            await store_guidance(g)
        if batch.sent_wall:
            hub.latency = (hub.latency + [(time.time() - batch.sent_wall) * 1000])[-200:]
            state["latency_ms"] = round(hub.latency[-1], 1)
            state["kpis"]["latency_p95_ms"] = round(float(np.quantile(hub.latency, 0.95)), 1)
        state["kpis"]["processing_ms"] = round((time.time() - received) * 1000, 1)
        await db.states.insert_one(dict(state))
        state.pop("_id", None)
        await hub.publish("state", state)
        return {"state": state, "actuation": s.actuation()}


@app.get("/api/state")
async def latest_state():
    return {"run": hub.run, "state": hub.session.state if hub.session else None,
            "guidance": list(hub.session.guidance.values()) if hub.session else []}


@app.get("/api/runs/{run_id}/series")
async def series(run_id: str):
    """Compact history for charts: one row per batch."""
    rows = []
    async for s in db.states.find({"run_id": run_id}, {"_id": 0, "t_s": 1, "kpis": 1, "compliance": 1}).sort("seq", 1):
        rows.append({"t_s": s["t_s"], "max_density": s["kpis"]["max_density"], "max_forecast_density": s["kpis"]["max_forecast_density"],
                     "exited_share": s["kpis"]["exited_share"], "zones_over_now": s["kpis"]["zones_over_now"], "compliance": s.get("compliance")})
    return rows


# ---------------------------------------------------------------------------------------- guidance (M4) and facilities
@app.get("/api/guidance")
async def guidance(run_id: str):
    return [clean(g) async for g in db.guidance.find({"run_id": run_id}).sort("version", 1)]


@app.post("/api/guidance/{guidance_id}/decision")
async def decide(guidance_id: str, d: Decision):
    async with hub.lock:
        s = active()
        if not s.eng.pending or s.eng.pending["id"] != guidance_id:
            raise HTTPException(409, "this proposal is no longer pending")
        g = s.decide(d.action, d.by, d.drop_zones)
        await store_guidance(g)
        return g


@app.put("/api/facilities/{zone_id}")
async def facility(zone_id: str, f: FacilityStatus, run_id: str | None = None):
    async with hub.lock:
        s = active(run_id)
        try:
            withdrawn = s.set_facility(zone_id, f.status)
        except Rejected as e:
            raise HTTPException(422, str(e))
        if withdrawn:
            await store_guidance(withdrawn)
        ev = {"run_id": hub.run["run_id"], "zone_id": zone_id, "status": f.status, "by": f.by, "t_s": hub.session.t, "at": now()}
        await db.facility_events.insert_one(dict(ev))
        await hub.publish("facility", ev)
        return ev


# ---------------------------------------------------------------------------------------- testbed evaluation (ground truth)
@app.post("/api/runs/{run_id}/evaluation")
async def evaluation(run_id: str, record: dict):
    """Ground truth from the testbed. Stored and shown for evaluation only; M3 and M4 never read it."""
    async with hub.lock:
        active(run_id)
        record["run_id"] = run_id
        initial = record.pop("initial_tracks", None)
        if "tracks" in record:
            if hub.replay is None:
                hub.replay = ReplayWriter(LIBRARY / (uuid4().hex+".sqlite"), run_id,
                                          RunControl(**hub.run["config"]), hub.venue)
            try:
                if initial is not None:
                    hub.replay.append(initial, [])
                hub.replay.append(record["tracks"], record.get("events", []))
            except (ValueError, KeyError) as error:
                raise HTTPException(422, str(error)) from error
        await db.evaluations.update_one({"run_id":run_id,"seq":record["seq"]},
                                        {"$set":{k:v for k,v in record.items() if k != "tracks"}}, upsert=True)
        await hub.publish("evaluation", record)
    return {"ok": True}


@app.post("/api/runs/{run_id}/result")
async def result(run_id: str, summary: dict):
    async with hub.lock:
        active(run_id)
        await db.runs.update_one({"run_id": run_id}, {"$set": {"result": summary}})
        hub.run["result"] = summary
        hub.proc = None
        await end_run("completed" if summary.get("completed") else "stopped")
    return {"ok": True}


# ---------------------------------------------------------------------------------------- live channel and static files
@app.websocket("/ws")
async def ws(sock: WebSocket):
    await sock.accept()
    hub.sockets.add(sock)
    try:
        await sock.send_text(json.dumps({"type": "hello", "data": await latest_state()}))
        while True:
            await sock.receive_text()
    except WebSocketDisconnect:
        pass
    finally:
        hub.sockets.discard(sock)


app.mount("/m1", StaticFiles(directory=M1_OUT), name="m1")
assembly_assets = COURSE_ASSETS / "m5_dashboard/public/assembly"
if assembly_assets.is_dir():
    app.mount("/assembly", StaticFiles(directory=assembly_assets), name="assembly")
if DIST.exists():
    app.mount("/assets", StaticFiles(directory=DIST / "assets"), name="assets")

    @app.get("/{path:path}")
    async def spa(path: str):
        f = DIST / path
        return FileResponse(f if path and f.is_file() else DIST / "index.html")
