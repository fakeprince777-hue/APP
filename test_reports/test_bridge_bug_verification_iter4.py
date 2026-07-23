#!/usr/bin/env python3
"""Focused iteration-4 bridge bug verification.

Validates the requested backend-only regression flow:
- stop simulator, capture /api/state bridge.total_signals baseline
- POST ~40 completed EURUSD_otc 1m candles worth of userscript-like ticks
- verify bridge ticks/candles and bridge.total_signals increment
- verify at least one newly generated EURUSD_otc signal appears
- verify simulator/start no longer 500s
- verify userscript v1.2 markers, heartbeat diag, and debug endpoint
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any

import requests


ROOT = Path("/app")
FRONTEND_ENV = ROOT / "frontend" / ".env"
OUT = ROOT / "test_reports" / "bridge_bug_test_results_iter4.json"


def backend_url() -> str:
    for line in FRONTEND_ENV.read_text().splitlines():
        if line.startswith("REACT_APP_BACKEND_URL="):
            return line.split("=", 1)[1].strip().rstrip("/")
    raise RuntimeError("REACT_APP_BACKEND_URL not found")


def req(method: str, url: str, **kwargs: Any) -> requests.Response:
    kwargs.setdefault("timeout", 60)
    return requests.request(method, url, **kwargs)


def make_trend_ticks(minutes: int = 41, ticks_per_minute: int = 4) -> list[dict[str, Any]]:
    """41 minutes => 40 closed candles + 1 current candle during sequential ingest."""
    now_ms = int(time.time() * 1000)
    start = ((now_ms - (minutes + 3) * 60_000) // 60_000) * 60_000
    ticks: list[dict[str, Any]] = []
    base = 1.087
    for m in range(minutes):
        trend = m * 0.00006
        wave = math.sin(m / 2.7) * 0.000025
        open_price = base + trend + wave
        prices = [
            open_price,
            open_price + 0.000025,
            open_price + 0.000055,
            open_price + 0.000040,
        ]
        for i, price in enumerate(prices[:ticks_per_minute]):
            ticks.append({
                "asset": "EURUSD_otc",
                "ts": start + m * 60_000 + i * (60_000 // ticks_per_minute),
                "price": round(price, 6),
            })
    return ticks


def json_body(resp: requests.Response) -> Any:
    try:
        return resp.json()
    except Exception:
        return {"raw": resp.text[:500]}


def valid_signal(s: dict[str, Any]) -> bool:
    return (
        s.get("asset") == "EURUSD_otc"
        and s.get("direction") in {"UP", "DOWN", "WAIT"}
        and isinstance(s.get("confidence"), int)
        and 0 <= s.get("confidence", -1) <= 100
        and s.get("tier") in {"PREMIUM", "HIGH", "MEDIUM", "REJECT"}
        and isinstance(s.get("signal_id"), str)
    )


def main() -> int:
    backend = backend_url()
    results: dict[str, Any] = {"backend": backend, "checks": []}

    def record(name: str, passed: bool, details: Any) -> None:
        results["checks"].append({"name": name, "passed": bool(passed), "details": details})
        print(("PASS" if passed else "FAIL") + f" - {name}: {details}")

    health = req("GET", f"{backend}/api/")
    record("health", health.status_code == 200 and json_body(health).get("status") == "ok", {"status": health.status_code, "body": health.text[:200]})

    stop = req("POST", f"{backend}/api/simulator/stop")
    record("simulator_stop_before_bridge", stop.status_code == 200 and json_body(stop).get("ok") is True, {"status": stop.status_code, "body": stop.text[:200]})
    time.sleep(0.3)

    state_before = json_body(req("GET", f"{backend}/api/state"))
    before_ticks = state_before.get("bridge", {}).get("total_ticks", 0)
    before_signals = state_before.get("bridge", {}).get("total_signals", 0)
    signals_before = json_body(req("GET", f"{backend}/api/signals?asset=EURUSD_otc&limit=25"))
    before_ids = {s.get("signal_id") for s in signals_before.get("signals", [])}
    test_start_ms = int(time.time() * 1000)
    results["state_before"] = state_before
    results["signals_before_count"] = signals_before.get("count")

    userscript = req("GET", f"{backend}/api/bridge/userscript.user.js")
    us_text = userscript.text
    markers = {
        "version_1_2": "@version      1.2.0" in us_text and "OTC SIGNAL BRIDGE v1.2" in us_text,
        "websocket_proxy": "new Proxy(NativeWS" in us_text,
        "prototype_addEventListener_patch": "NativeWS.prototype.addEventListener" in us_text,
        "prototype_onmessage_patch": "Object.defineProperty(NativeWS.prototype, 'onmessage'" in us_text,
        "worker_override": "window.Worker" in us_text and "importScripts" in us_text,
        "dom_polling": "function readDomPriceAndAsset" in us_text and "setInterval" in us_text,
    }
    record("userscript_v1_2_markers", userscript.status_code == 200 and all(markers.values()), markers)

    debug_payload = {"session": "qa-iter4-debug", "url": "wss://qa.example/ws", "sample": "42[\"unknown\",{\"x\":1}]"}
    debug = req("POST", f"{backend}/api/bridge/debug", json=debug_payload)
    record("bridge_debug", debug.status_code == 200 and json_body(debug).get("ok") is True, {"status": debug.status_code, "body": debug.text[:200]})

    heartbeat_payload = {
        "session": "qa-iter4-heartbeat",
        "ws_url": "wss://qa.example/socket.io/",
        "current_asset": "EURUSD_otc",
        "raw": 21,
        "parse_fails": 2,
        "ticks_extracted": 13,
        "dom_ticks": 3,
        "sockets": 5,
    }
    heartbeat = req("POST", f"{backend}/api/bridge/heartbeat", json=heartbeat_payload)
    status_after_hb = json_body(req("GET", f"{backend}/api/bridge/status"))
    expected_diag = {k: heartbeat_payload[k] for k in ["raw", "parse_fails", "ticks_extracted", "dom_ticks", "sockets"]}
    record("bridge_heartbeat_diag", heartbeat.status_code == 200 and json_body(heartbeat).get("ok") is True and status_after_hb.get("diag") == expected_diag, {"status": heartbeat.status_code, "diag": status_after_hb.get("diag"), "expected": expected_diag})

    ticks = make_trend_ticks(minutes=41, ticks_per_minute=4)
    frames_payload = {
        "session": "qa-iter4-41m",
        "ws_url": "wss://po.example/socket.io/?EIO=4&transport=websocket",
        "current_asset": "EURUSD_otc",
        "ticks": ticks,
    }
    frames = req("POST", f"{backend}/api/bridge/frames", json=frames_payload)
    frames_body = json_body(frames)
    record("bridge_frames_41m", frames.status_code == 200 and frames_body.get("ok") is True and frames_body.get("accepted") == len(ticks), {"status": frames.status_code, "body": frames_body, "posted_ticks": len(ticks)})

    time.sleep(1.0)
    status_after_frames = json_body(req("GET", f"{backend}/api/bridge/status"))
    candles = json_body(req("GET", f"{backend}/api/candles/EURUSD_otc?limit=100"))
    state_after_frames = json_body(req("GET", f"{backend}/api/state"))
    signals_after = json_body(req("GET", f"{backend}/api/signals?asset=EURUSD_otc&limit=25"))

    tick_delta = status_after_frames.get("total_ticks", 0) - before_ticks
    signal_delta = state_after_frames.get("bridge", {}).get("total_signals", 0) - before_signals
    new_signals = [
        s for s in signals_after.get("signals", [])
        if s.get("signal_id") not in before_ids and s.get("generated_at", 0) >= test_start_ms
    ]
    record("bridge_mode_live_ticks", status_after_frames.get("mode") == "BRIDGE" and status_after_frames.get("status") in {"live", "stalled"} and tick_delta >= len(ticks), {"mode": status_after_frames.get("mode"), "status": status_after_frames.get("status"), "tick_delta": tick_delta, "total_ticks": status_after_frames.get("total_ticks")})
    record("candles_created", candles.get("count", 0) >= 40, {"count": candles.get("count"), "current_present": candles.get("current") is not None})
    record("signals_generated_required", signal_delta > 0 and len(new_signals) > 0 and valid_signal(new_signals[0]), {"signal_delta": signal_delta, "before_total_signals": before_signals, "after_total_signals": state_after_frames.get("bridge", {}).get("total_signals"), "new_signal_count_in_api": len(new_signals), "first_new_signal": new_signals[0] if new_signals else None})

    # Regression: simulator/start should not 500 due None EMA50/EMA100 indicator round.
    sim_stop = req("POST", f"{backend}/api/simulator/stop")
    sim_start = req("POST", f"{backend}/api/simulator/start?count=4")
    sim_start_body = json_body(sim_start)
    sim_state = json_body(req("GET", f"{backend}/api/state"))
    record("simulator_start_no_500", sim_start.status_code == 200 and sim_start_body.get("ok") is True and sim_state.get("bridge", {}).get("mode") == "SIMULATED", {"status": sim_start.status_code, "body": sim_start_body, "mode": sim_state.get("bridge", {}).get("mode"), "total_signals": sim_state.get("bridge", {}).get("total_signals")})
    sim_cleanup = req("POST", f"{backend}/api/simulator/stop")
    record("simulator_stop_cleanup", sim_cleanup.status_code == 200 and json_body(sim_cleanup).get("ok") is True, {"status": sim_cleanup.status_code, "body": sim_cleanup.text[:200]})

    results.update({
        "state_after_frames": state_after_frames,
        "bridge_status_after_frames": status_after_frames,
        "candles_after": {
            "count": candles.get("count"),
            "first": candles.get("candles", [None])[0] if candles.get("candles") else None,
            "last": candles.get("candles", [None])[-1] if candles.get("candles") else None,
            "current": candles.get("current"),
        },
        "signals_after_count": signals_after.get("count"),
        "new_signals": new_signals[:5],
        "before_ticks": before_ticks,
        "before_signals": before_signals,
        "tick_delta": tick_delta,
        "signal_delta": signal_delta,
    })
    OUT.write_text(json.dumps(results, indent=2, sort_keys=True))
    print(f"Wrote {OUT}")

    required_names = {
        "health", "simulator_stop_before_bridge", "userscript_v1_2_markers", "bridge_debug",
        "bridge_heartbeat_diag", "bridge_frames_41m", "bridge_mode_live_ticks", "candles_created",
        "signals_generated_required", "simulator_start_no_500", "simulator_stop_cleanup",
    }
    passed = {c["name"] for c in results["checks"] if c["passed"]}
    return 0 if required_names <= passed else 2


if __name__ == "__main__":
    raise SystemExit(main())