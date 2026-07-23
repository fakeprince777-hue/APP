"""Backend tests for OTC Signal Intelligence.

Covers all endpoints listed in the review request. Uses public URL from
REACT_APP_BACKEND_URL so we test what the user actually sees.
"""
from __future__ import annotations

import csv
import io
import json
import os
import time
from typing import Any

import pytest
import requests
import websockets  # type: ignore


BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "").rstrip("/")
if not BASE_URL:
    # Fallback to the frontend .env file if the env var is not exported
    env_path = "/app/frontend/.env"
    if os.path.exists(env_path):
        with open(env_path) as fh:
            for line in fh:
                if line.startswith("REACT_APP_BACKEND_URL="):
                    BASE_URL = line.split("=", 1)[1].strip().rstrip("/")
                    break

assert BASE_URL, "REACT_APP_BACKEND_URL is required to run these tests"

API = f"{BASE_URL}/api"
WS_URL = BASE_URL.replace("https://", "wss://").replace("http://", "ws://") + "/api/ws"


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------
@pytest.fixture(scope="session")
def http() -> requests.Session:
    s = requests.Session()
    s.headers.update({"Content-Type": "application/json"})
    return s


@pytest.fixture(scope="session", autouse=True)
def simulator_running(http: requests.Session):
    """Ensure the simulator is started so signals accumulate for tests."""
    r = http.post(f"{API}/simulator/start", params={"count": 8}, timeout=30)
    assert r.status_code == 200, f"simulator/start failed: {r.status_code} {r.text}"
    body = r.json()
    assert body.get("ok") is True
    # Give the pipeline a couple of seconds to broadcast signals
    time.sleep(3)
    yield
    # Note: we intentionally leave the simulator running for later tests;
    # test_simulator_stop() will explicitly stop it at the end.


# ---------------------------------------------------------------------------
# Health & catalog
# ---------------------------------------------------------------------------
class TestHealth:
    def test_root_health(self, http: requests.Session):
        r = http.get(f"{API}/", timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "ok"
        assert data["app"] == "OTC Signal Intelligence"
        assert "version" in data


class TestAssets:
    def test_assets_catalog(self, http: requests.Session):
        r = http.get(f"{API}/assets", timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert isinstance(data.get("assets"), list)
        assert data["count"] == len(data["assets"])
        assert data["count"] >= 100, f"expected >=100 OTC assets, got {data['count']}"

        cats = {a.get("category") for a in data["assets"]}
        expected = {"forex", "crypto", "commodity", "stock", "index"}
        missing = expected - cats
        assert not missing, f"missing categories: {missing}"

        # Every asset must look like an OTC pair
        assert all(a.get("symbol", "").endswith("_otc") for a in data["assets"])


# ---------------------------------------------------------------------------
# Bridge status + userscript
# ---------------------------------------------------------------------------
class TestBridge:
    def test_bridge_status_shape(self, http: requests.Session):
        r = http.get(f"{API}/bridge/status", timeout=15)
        assert r.status_code == 200
        d = r.json()
        for k in ("mode", "status", "total_ticks", "total_signals", "flush_latency_ms"):
            assert k in d, f"missing key {k}"
        assert d["mode"] in ("IDLE", "SIMULATED", "BRIDGE")

    def test_userscript_valid(self, http: requests.Session):
        r = http.get(f"{API}/bridge/userscript.user.js", timeout=15)
        assert r.status_code == 200
        text = r.text
        assert "// ==UserScript==" in text, "missing Tampermonkey header"
        assert "// ==/UserScript==" in text
        # The userscript must reference our backend so users don't have to
        # edit anything after install.
        assert BASE_URL in text, "userscript does not reference backend URL"
        # Should reference /api/bridge/frames as INGEST target
        assert "/api/bridge/frames" in text


# ---------------------------------------------------------------------------
# Simulator + signals pipeline
# ---------------------------------------------------------------------------
class TestSimulatorPipeline:
    def test_bridge_shows_simulated_after_start(self, http: requests.Session):
        # Poll for up to ~10s to allow warmup+tick generation to finish.
        deadline = time.time() + 10
        snap: dict[str, Any] = {}
        while time.time() < deadline:
            snap = http.get(f"{API}/bridge/status", timeout=15).json()
            if snap.get("mode") == "SIMULATED" and snap.get("total_ticks", 0) > 1000 and snap.get("total_signals", 0) > 0:
                break
            time.sleep(1)
        assert snap.get("mode") == "SIMULATED", f"mode={snap.get('mode')}"
        assert snap.get("total_ticks", 0) > 1000, f"total_ticks={snap.get('total_ticks')}"
        assert snap.get("total_signals", 0) > 0, f"total_signals={snap.get('total_signals')}"

    def test_candles_eurusd(self, http: requests.Session):
        r = http.get(f"{API}/candles/EURUSD_otc", timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert d["asset"] == "EURUSD_otc"
        assert isinstance(d["candles"], list)
        assert len(d["candles"]) > 0, "no candles for EURUSD_otc"
        expected_keys = {"open_time", "open", "high", "low", "close", "ticks", "ok"}
        first = d["candles"][0]
        missing = expected_keys - set(first.keys())
        assert not missing, f"missing candle keys: {missing}; got {list(first.keys())}"

    def test_signals_shape(self, http: requests.Session):
        # Give the engine a moment to produce signals
        r = http.get(f"{API}/signals", params={"limit": 10}, timeout=15)
        assert r.status_code == 200
        d = r.json()
        assert isinstance(d.get("signals"), list)
        assert d["count"] == len(d["signals"])
        assert d["count"] > 0, "no signals emitted after simulator warmup"

        required = {
            "signal_id", "asset", "direction", "confidence", "tier",
            "entry_time", "expiry_time", "entry_price", "regime",
            "reason", "data_quality", "indicators",
        }
        for s in d["signals"]:
            missing = required - set(s.keys())
            assert not missing, f"signal missing keys {missing}; got {list(s.keys())}"
            assert s["direction"] in ("UP", "DOWN", "WAIT"), f"bad direction {s['direction']}"
            assert 0 <= float(s["confidence"]) <= 100, f"confidence {s['confidence']} out of range"
            assert s["tier"] in ("PREMIUM", "HIGH", "MEDIUM", "REJECT"), f"bad tier {s['tier']}"
            assert isinstance(s["indicators"], dict)


# ---------------------------------------------------------------------------
# Bridge frames + heartbeat
# ---------------------------------------------------------------------------
class TestBridgeIngest:
    def test_post_frames_switches_mode_and_increments(self, http: requests.Session):
        before = http.get(f"{API}/bridge/status", timeout=15).json()
        before_ticks = before.get("total_ticks", 0)

        now_ms = int(time.time() * 1000)
        payload = {
            "session": "TEST_sess_bridge",
            "ws_url": "wss://example.test/ws",
            "current_asset": "EURUSD_otc",
            "ticks": [
                {"asset": "EURUSD_otc", "ts": now_ms + i * 200, "price": 1.1000 + i * 0.0001}
                for i in range(5)
            ],
        }
        r = http.post(f"{API}/bridge/frames", data=json.dumps(payload), timeout=15)
        assert r.status_code == 200
        rd = r.json()
        assert rd["ok"] is True
        assert rd["accepted"] == 5

        after = http.get(f"{API}/bridge/status", timeout=15).json()
        assert after["mode"] == "BRIDGE", f"expected BRIDGE mode, got {after['mode']}"
        assert after["total_ticks"] >= before_ticks + 5, (
            f"total_ticks did not increment: before={before_ticks} after={after['total_ticks']}"
        )

    def test_heartbeat_updates_status(self, http: requests.Session):
        payload = {
            "session": "TEST_sess_hb",
            "ws_url": "wss://example.test/heartbeat",
            "current_asset": "GBPUSD_otc",
            "sockets": 1,
        }
        r = http.post(f"{API}/bridge/heartbeat", data=json.dumps(payload), timeout=15)
        assert r.status_code == 200
        rd = r.json()
        assert rd["ok"] is True
        assert isinstance(rd.get("server_ms"), int)

        snap = http.get(f"{API}/bridge/status", timeout=15).json()
        assert snap["session"] == "TEST_sess_hb"
        assert snap["ws_url"] == "wss://example.test/heartbeat"
        assert snap["current_asset"] == "GBPUSD_otc"


# ---------------------------------------------------------------------------
# CSV export
# ---------------------------------------------------------------------------
class TestExport:
    def test_csv_export(self, http: requests.Session):
        r = http.get(f"{API}/export/csv/EURUSD_otc", timeout=15)
        assert r.status_code == 200
        ctype = r.headers.get("content-type", "")
        assert "text/csv" in ctype, f"unexpected content-type: {ctype}"
        text = r.text
        first_line = text.splitlines()[0]
        assert first_line == "open_time_ms,open,high,low,close,ticks,ok", (
            f"unexpected header: {first_line}"
        )
        # Ensure at least one data row parses cleanly
        reader = csv.reader(io.StringIO(text))
        rows = list(reader)
        assert len(rows) >= 2, "CSV export contained no data rows"


# ---------------------------------------------------------------------------
# WebSocket
# ---------------------------------------------------------------------------
class TestWebSocket:
    @pytest.mark.asyncio
    async def test_ws_hello_and_state(self):
        async with websockets.connect(WS_URL, ping_interval=None, open_timeout=15) as ws:
            first = json.loads(await _recv(ws, timeout=15))
            assert first.get("type") == "hello"
            assert "state" in first
            # Wait for a periodic state or tick frame
            got_state_like = False
            deadline = time.time() + 20
            while time.time() < deadline and not got_state_like:
                msg = json.loads(await _recv(ws, timeout=10))
                if msg.get("type") in ("state", "tick", "candle_close", "signal"):
                    got_state_like = True
            assert got_state_like, "no periodic state/tick frames received"


async def _recv(ws, timeout: float):
    import asyncio as _a
    return await _a.wait_for(ws.recv(), timeout=timeout)


# ---------------------------------------------------------------------------
# Simulator stop (runs last)
# ---------------------------------------------------------------------------
class TestSimulatorStop:
    def test_zzz_stop_simulator(self, http: requests.Session):
        r = http.post(f"{API}/simulator/stop", timeout=15)
        assert r.status_code == 200
        assert r.json() == {"ok": True}
