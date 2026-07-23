"""OTC Signal Intelligence — FastAPI backend.

Endpoints (all prefixed /api):
  GET  /api/                        - health
  GET  /api/assets                  - Pocket Option OTC catalog
  POST /api/bridge/frames           - userscript pushes tick batches here
  POST /api/bridge/heartbeat        - userscript liveness pings
  GET  /api/bridge/status           - bridge state + latency + WS url
  GET  /api/bridge/userscript.user.js - install script
  GET  /api/candles/{asset}?limit=  - candle history
  GET  /api/signals?asset=&limit=   - recent signals
  GET  /api/signals/current/{asset} - latest signal for asset
  GET  /api/state                   - global state summary
  POST /api/simulator/start         - start synthetic feed (dev/demo)
  POST /api/simulator/stop
  GET  /api/export/csv/{asset}      - CSV of last N candles
  WS   /api/ws                      - dashboard live stream
"""
from __future__ import annotations

from fastapi import FastAPI, APIRouter, WebSocket, WebSocketDisconnect, HTTPException, Query
from fastapi.responses import PlainTextResponse, Response
from starlette.middleware.cors import CORSMiddleware
from motor.motor_asyncio import AsyncIOMotorClient
from dotenv import load_dotenv
from pydantic import BaseModel, Field
from typing import List, Optional
from pathlib import Path
from datetime import datetime, timezone
import os
import time
import asyncio
import json
import logging
import io
import csv

from assets import CATALOG, CATALOG_MAP
from candles import CandleEngine
from signals import SignalEngine, Signal
from simulator import TickSimulator
from bridge_userscript import build_userscript

ROOT_DIR = Path(__file__).parent
load_dotenv(ROOT_DIR / ".env")

mongo_url = os.environ["MONGO_URL"]
client = AsyncIOMotorClient(mongo_url)
db = client[os.environ["DB_NAME"]]

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
log = logging.getLogger("otc-signal")

app = FastAPI(title="OTC Signal Intelligence", version="1.0.0")
router = APIRouter(prefix="/api")


class BridgeState:
    def __init__(self):
        self.session: Optional[str] = None
        self.ws_url: Optional[str] = None
        self.current_asset: Optional[str] = None
        self.last_frame_ms: int = 0
        self.last_flush_latency_ms: int = 0
        self.total_ticks: int = 0
        self.total_signals: int = 0
        self.mode: str = "IDLE"
        self.last_signals: dict[str, dict] = {}
        self.status = "disconnected"
        self.diag: dict = {}

    def snapshot(self) -> dict:
        now_ms = int(time.time() * 1000)
        age = now_ms - self.last_frame_ms if self.last_frame_ms else -1
        if self.mode == "BRIDGE":
            self.status = "live" if 0 <= age < 5000 else ("stalled" if 0 <= age < 15000 else "disconnected")
        elif self.mode == "SIMULATED":
            self.status = "simulated"
        else:
            self.status = "disconnected"
        return {
            "mode": self.mode,
            "status": self.status,
            "session": self.session,
            "ws_url": self.ws_url,
            "current_asset": self.current_asset,
            "last_frame_ms": self.last_frame_ms,
            "last_frame_age_ms": age,
            "flush_latency_ms": self.last_flush_latency_ms,
            "total_ticks": self.total_ticks,
            "total_signals": self.total_signals,
            "diag": self.diag,
        }


bridge = BridgeState()
candle_engine = CandleEngine()
signal_engine = SignalEngine()


class Hub:
    def __init__(self):
        self.clients: set[WebSocket] = set()

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self.clients.add(ws)

    def disconnect(self, ws: WebSocket):
        self.clients.discard(ws)

    async def broadcast(self, payload: dict):
        if not self.clients:
            return
        msg = json.dumps(payload)
        dead = []
        for c in list(self.clients):
            try:
                await c.send_text(msg)
            except Exception:
                dead.append(c)
        for d in dead:
            self.clients.discard(d)


hub = Hub()


async def _handle_tick(symbol: str, ts_ms: int, price: float):
    bridge.total_ticks += 1
    bridge.last_frame_ms = int(time.time() * 1000)
    if not bridge.current_asset:
        bridge.current_asset = symbol
    closed = candle_engine.add_tick(symbol, ts_ms, price)
    st = candle_engine.state(symbol)
    if st.current is not None:
        await hub.broadcast({
            "type": "tick",
            "asset": symbol,
            "ts": ts_ms,
            "price": price,
            "candle": st.current.to_dict(),
        })
    for c in closed:
        await _on_candle_close(symbol, c)


async def _on_candle_close(symbol: str, candle):
    doc = candle.to_dict()
    doc["asset"] = symbol
    doc["_key"] = f"{symbol}:{candle.open_time}"
    try:
        await db.candles_1m.update_one({"_key": doc["_key"]}, {"$set": doc}, upsert=True)
    except Exception as e:
        log.warning("persist candle failed: %s", e)
    series = [c.to_dict() for c in candle_engine.get_candles(symbol, count=500, include_current=False)]
    if not series:
        return
    try:
        sig = signal_engine.evaluate(symbol, series)
    except Exception as e:
        log.warning("signal evaluate failed for %s: %s", symbol, e)
        sig = None
    if sig is None:
        return
    bridge.total_signals += 1
    bridge.last_signals[symbol] = sig.to_dict()
    try:
        await db.signals.insert_one({**sig.to_dict()})
    except Exception as e:
        log.warning("persist signal failed: %s", e)
    await hub.broadcast({"type": "signal", "signal": sig.to_dict()})
    await hub.broadcast({"type": "candle_close", "asset": symbol, "candle": doc})


class Tick(BaseModel):
    asset: str
    ts: int
    price: float


class FramesIn(BaseModel):
    session: Optional[str] = None
    ws_url: Optional[str] = None
    current_asset: Optional[str] = None
    ticks: List[dict] = Field(default_factory=list)


class HeartbeatIn(BaseModel):
    session: Optional[str] = None
    ws_url: Optional[str] = None
    current_asset: Optional[str] = None
    sockets: Optional[int] = 0
    raw: Optional[int] = 0
    parse_fails: Optional[int] = 0
    ticks_extracted: Optional[int] = 0
    dom_ticks: Optional[int] = 0


class DebugSampleIn(BaseModel):
    session: Optional[str] = None
    url: Optional[str] = None
    sample: str


@router.get("/")
async def root():
    return {"app": "OTC Signal Intelligence", "version": "1.0.0", "status": "ok"}


@router.get("/assets")
async def list_assets():
    return {"count": len(CATALOG), "assets": CATALOG}


@router.get("/bridge/status")
async def bridge_status():
    return bridge.snapshot()


@router.get("/bridge/userscript.user.js", response_class=PlainTextResponse)
async def bridge_userscript(request_backend: Optional[str] = None):
    backend = request_backend or os.environ.get("PUBLIC_BACKEND_URL", "")
    return PlainTextResponse(build_userscript(backend), media_type="application/javascript")


@router.post("/bridge/frames")
async def bridge_frames(payload: FramesIn):
    bridge.mode = "BRIDGE"
    if payload.session:
        bridge.session = payload.session
    if payload.ws_url:
        bridge.ws_url = payload.ws_url
    if payload.current_asset:
        bridge.current_asset = payload.current_asset
    t0 = time.perf_counter()
    accepted = 0
    rejected = 0
    for t in payload.ticks:
        try:
            asset = t.get("asset") if isinstance(t, dict) else None
            price = t.get("price") if isinstance(t, dict) else None
            ts_raw = t.get("ts") if isinstance(t, dict) else None
            if not isinstance(asset, str) or not asset:
                rejected += 1; continue
            if not isinstance(price, (int, float)) or price is None:
                rejected += 1; continue
            price_f = float(price)
            if price_f != price_f or price_f <= 0 or price_f == float("inf"):  # NaN/inf/<=0
                rejected += 1; continue
            if isinstance(ts_raw, (int, float)):
                ts_ms = int(ts_raw)
            else:
                ts_ms = int(time.time() * 1000)
            await _handle_tick(asset, ts_ms, price_f)
            accepted += 1
        except Exception as e:
            rejected += 1
            log.warning("bad tick skipped: %s (%s)", e, t)
    bridge.last_flush_latency_ms = int((time.perf_counter() - t0) * 1000)
    try:
        await db.raw_frames.insert_one({
            "ts": int(time.time() * 1000),
            "session": payload.session,
            "ws_url": payload.ws_url,
            "current_asset": payload.current_asset,
            "count": len(payload.ticks),
        })
    except Exception:
        pass
    return {"ok": True, "accepted": accepted, "rejected": rejected, "latency_ms": bridge.last_flush_latency_ms}


@router.post("/bridge/heartbeat")
async def bridge_heartbeat(payload: HeartbeatIn):
    if payload.session:
        bridge.session = payload.session
    if payload.ws_url:
        bridge.ws_url = payload.ws_url
    if payload.current_asset:
        bridge.current_asset = payload.current_asset
    bridge.diag = {
        "raw": payload.raw or 0,
        "parse_fails": payload.parse_fails or 0,
        "ticks_extracted": payload.ticks_extracted or 0,
        "dom_ticks": payload.dom_ticks or 0,
        "sockets": payload.sockets or 0,
    }
    return {"ok": True, "server_ms": int(time.time() * 1000)}


@router.post("/bridge/debug")
async def bridge_debug(payload: DebugSampleIn):
    log.info("bridge-debug url=%s sample=%s", payload.url, payload.sample[:200])
    try:
        await db.raw_frames.insert_one({
            "ts": int(time.time() * 1000),
            "session": payload.session,
            "ws_url": payload.url,
            "kind": "debug_sample",
            "sample": payload.sample[:1000],
        })
    except Exception:
        pass
    return {"ok": True}


@router.get("/candles/{asset}")
async def get_candles(asset: str, limit: int = 200):
    st = candle_engine.state(asset)
    live = [c.to_dict() for c in st.candles][-limit:]
    if not live:
        docs = await db.candles_1m.find({"asset": asset}, {"_id": 0, "_key": 0}).sort("open_time", -1).to_list(limit)
        live = list(reversed(docs))
    return {"asset": asset, "count": len(live), "candles": live, "current": st.current.to_dict() if st.current else None}


@router.get("/signals")
async def get_signals(asset: Optional[str] = None, limit: int = 25):
    q = {"asset": asset} if asset else {}
    docs = await db.signals.find(q, {"_id": 0}).sort("generated_at", -1).to_list(limit)
    return {"count": len(docs), "signals": docs}


@router.get("/signals/current/{asset}")
async def current_signal(asset: str):
    s = bridge.last_signals.get(asset)
    if not s:
        doc = await db.signals.find_one({"asset": asset}, {"_id": 0}, sort=[("generated_at", -1)])
        s = doc
    return {"signal": s}


@router.get("/scanner")
async def scanner():
    """Rank ALL tracked assets by latest signal quality + freshness.

    Returns a list ordered by tier (PREMIUM > HIGH > MEDIUM > REJECT/WAIT), then confidence, then freshness.
    """
    tier_rank = {"PREMIUM": 4, "HIGH": 3, "MEDIUM": 2, "REJECT": 1}
    rows: list[dict] = []
    for sym, st in candle_engine.assets.items():
        closed = [c.to_dict() for c in st.candles]
        if len(closed) < 15:
            rows.append({
                "asset": sym,
                "direction": "WAIT",
                "confidence": 0,
                "tier": "WARMUP",
                "candles": len(closed),
                "regime": "—",
                "reason": f"warmup {len(closed)}/15",
                "last_price": st.current.close if st.current else (closed[-1]["close"] if closed else None),
                "generated_at": 0,
                "entry_time": 0,
                "expiry_time": 0,
            })
            continue
        sig = signal_engine.evaluate(sym, closed)
        if sig is None:
            continue
        rows.append({
            "asset": sym,
            "direction": sig.direction,
            "confidence": sig.confidence,
            "tier": sig.tier,
            "candles": len(closed),
            "regime": sig.regime,
            "reason": sig.reason,
            "last_price": sig.entry_price,
            "generated_at": sig.generated_at,
            "entry_time": sig.entry_time,
            "expiry_time": sig.expiry_time,
            "signal_id": sig.signal_id,
        })
    rows.sort(key=lambda r: (
        -tier_rank.get(r["tier"], 0),
        -r["confidence"],
        -r["generated_at"],
    ))
    return {"count": len(rows), "rows": rows}



async def full_state():
    top = list(bridge.last_signals.values())[-25:]
    return {
        "bridge": bridge.snapshot(),
        "assets_tracked": list(candle_engine.assets.keys()),
        "recent_signals": top,
    }


_sim: Optional[TickSimulator] = None


@router.post("/simulator/start")
async def sim_start(count: int = Query(8, ge=1, le=40)):
    global _sim
    if _sim is not None:
        _sim.stop()
    picks = [
        "EURUSD_otc", "GBPUSD_otc", "USDJPY_otc", "XAUUSD_otc",
        "BTCUSD_otc", "ETHUSD_otc", "#AAPL_otc", "#TSLA_otc",
    ][:count]
    _sim = TickSimulator(picks, _handle_tick)
    await _sim.warmup(minutes=120)
    _sim.start()
    bridge.mode = "SIMULATED"
    bridge.session = f"sim-{int(time.time())}"
    bridge.ws_url = "simulated://internal"
    return {"ok": True, "assets": picks}


@router.post("/simulator/stop")
async def sim_stop():
    global _sim
    if _sim is not None:
        _sim.stop()
        _sim = None
    bridge.mode = "IDLE"
    return {"ok": True}


@router.get("/export/csv/{asset}")
async def export_csv(asset: str, limit: int = 1000):
    st = candle_engine.state(asset)
    rows = [c.to_dict() for c in st.candles][-limit:]
    if not rows:
        docs = await db.candles_1m.find({"asset": asset}, {"_id": 0, "_key": 0}).sort("open_time", -1).to_list(limit)
        rows = list(reversed(docs))
    buf = io.StringIO()
    w = csv.writer(buf)
    w.writerow(["open_time_ms", "open", "high", "low", "close", "ticks", "ok"])
    for r in rows:
        w.writerow([r["open_time"], r["open"], r["high"], r["low"], r["close"], r.get("ticks", 0), r.get("ok", True)])
    return Response(buf.getvalue(), media_type="text/csv", headers={"Content-Disposition": f'attachment; filename="{asset}.csv"'})


@router.websocket("/ws")
async def ws_endpoint(ws: WebSocket):
    await hub.connect(ws)
    try:
        await ws.send_text(json.dumps({"type": "hello", "state": bridge.snapshot()}))
        while True:
            try:
                await asyncio.wait_for(ws.receive_text(), timeout=15)
            except asyncio.TimeoutError:
                await ws.send_text(json.dumps({"type": "state", "state": bridge.snapshot()}))
    except WebSocketDisconnect:
        pass
    finally:
        hub.disconnect(ws)


async def periodic_state():
    tick = 0
    while True:
        try:
            await asyncio.sleep(2)
            tick += 1
            now_ms = int(time.time() * 1000)
            closed = candle_engine.close_stale(now_ms)
            for sym, c in closed:
                await _on_candle_close(sym, c)
            await hub.broadcast({"type": "state", "state": bridge.snapshot()})
            # Broadcast full scanner ranking every ~4s (every 2nd loop)
            if tick % 2 == 0:
                try:
                    scan = await scanner()
                    await hub.broadcast({"type": "scanner", "scanner": scan})
                except Exception as e:
                    log.warning("scanner broadcast failed: %s", e)
        except Exception as e:
            log.exception("state loop error: %s", e)


@app.on_event("startup")
async def _startup():
    try:
        await db.candles_1m.create_index([("asset", 1), ("open_time", 1)], unique=True)
        await db.signals.create_index([("asset", 1), ("generated_at", -1)])
    except Exception as e:
        log.warning("index creation failed: %s", e)
    asyncio.create_task(periodic_state())
    log.info("OTC Signal Intelligence backend ready")


@app.on_event("shutdown")
async def _shutdown():
    if _sim is not None:
        _sim.stop()
    client.close()


app.include_router(router)

app.add_middleware(
    CORSMiddleware,
    allow_credentials=True,
    allow_origins=os.environ.get("CORS_ORIGINS", "*").split(","),
    allow_methods=["*"],
    allow_headers=["*"],
)
