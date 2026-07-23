#!/usr/bin/env python3
"""Focused bridge bug verification for OTC Signal Intelligence.

Tests the exact reported bridge/userscript flow:
- v1.2 userscript markers
- debug + heartbeat diagnostic endpoints
- synthetic userscript POST /api/bridge/frames for 40+ minutes of EURUSD_otc 1m ticks
- verifies BRIDGE mode/tick increments and whether signals are emitted after ~30 closed candles
"""
from __future__ import annotations

import json
import math
import time
from pathlib import Path
from typing import Any

try:
    import requests
except ImportError as exc:  # pragma: no cover
    raise SystemExit(f"requests is required for this test script: {exc}")

ROOT = Path("/app")
FRONTEND_ENV = ROOT / "frontend" / ".env"
OUT = ROOT / "test_reports" / "bridge_bug_test_results.json"


def read_backend_url() -> str:
    for line in FRONTEND_ENV.read_text().splitlines():
        if line.startswith("REACT_APP_BACKEND_URL="):
            return line.split("=", 1)[1].strip().rstrip("/")
    raise RuntimeError("REACT_APP_BACKEND_URL not found")


def req(method: str, url: str, **kwargs: Any) -> requests.Response:
    kwargs.setdefault("timeout", 20)
    return requests.request(method, url, **kwargs)


def make_ticks(minutes: int = 41, ticks_per_minute: int = 3) -> list[dict[str, Any]]:
    # Align to an old completed minute so all but the final minute close synchronously.
    now_ms = int(time.time() * 1000)
    start = (now_ms - (minutes + 10) * 60_000) // 60_000 * 60_000
    ticks: list[dict[str, Any]] = []
    base = 1.08000
    for m in range(minutes):
        # Clear but realistic uptrend with small oscillation and intra-candle range.
        trend = m * 0.00008
        wave = math.sin(m / 3) * 0.00003
        open_price = base + trend + wave
        vals = [open_price, open_price + 0.00005, open_price + 0.00003]
        for i, price in enumerate(vals[:ticks_per_minute]):
            ticks.append({
                "asset": "EURUSD_otc",
                "ts": start + m * 60_000 + i * 20_000,
                "price": round(price, 6),
            })
    return ticks


def main() -> int:
    backend = read_backend_url()
    results: dict[str, Any] = {"backend": backend, "checks": []}

    def record(name: str, passed: bool, details: Any) -> None:
        results["checks"].append({"name": name, "passed": bool(passed), "details": details})
        print(("PASS" if passed else "FAIL") + f" - {name}: {details}")

    # Health and simulator stop to isolate BRIDGE path.
    health = req("GET", f"{backend}/api/")
    record("health", health.status_code == 200 and health.json().get("status") == "ok", {"status": health.status_code, "body": health.text[:200]})

    stop = req("POST", f"{backend}/api/simulator/stop")
    record("simulator_stop", stop.status_code == 200 and stop.json().get("ok") is True, {"status": stop.status_code, "body": stop.text[:200]})
    time.sleep(0.5)

    state_before = req("GET", f"{backend}/api/state").json()
    before_ticks = state_before.get("bridge", {}).get("total_ticks", 0)
    before_signals = state_before.get("bridge", {}).get("total_signals", 0)
    results["state_before"] = state_before

    # Userscript v1.2 content checks.
    us = req("GET", f"{backend}/api/bridge/userscript.user.js")
    text = us.text
    markers = {
        "version_1_2": "@version      1.2.0" in text and "OTC SIGNAL BRIDGE v1.2" in text,
        "websocket_proxy": "new Proxy(NativeWS" in text,
        "prototype_addEventListener_patch": "NativeWS.prototype.addEventListener" in text,
        "prototype_onmessage_patch": "Object.defineProperty(NativeWS.prototype, 'onmessage'" in text,
        "worker_override_importScripts": "window.Worker" in text and "importScripts" in text,
        "dom_polling_fallback": "function readDomPriceAndAsset" in text,
    }
    record("userscript_v1_2_markers", us.status_code == 200 and all(markers.values()), markers)

    # Debug endpoint accepts sample.
    dbg_payload = {"session": "qa-bridge-debug", "url": "wss://qa.example/ws", "sample": "42[\"unknown\",{\"x\":1}]"}
    dbg = req("POST", f"{backend}/api/bridge/debug", json=dbg_payload)
    record("debug_endpoint", dbg.status_code == 200 and dbg.json().get("ok") is True, {"status": dbg.status_code, "body": dbg.text[:200]})

    # Heartbeat diag fields accepted and exposed.
    hb_payload = {
        "session": "qa-bridge-heartbeat",
        "ws_url": "wss://qa.example/stream",
        "current_asset": "EURUSD_otc",
        "raw": 17,
        "parse_fails": 3,
        "ticks_extracted": 9,
        "dom_ticks": 2,
        "sockets": 4,
    }
    hb = req("POST", f"{backend}/api/bridge/heartbeat", json=hb_payload)
    status_after_hb = req("GET", f"{backend}/api/bridge/status").json()
    expected_diag = {k: hb_payload[k] for k in ["raw", "parse_fails", "ticks_extracted", "dom_ticks", "sockets"]}
    record(
        "heartbeat_diag",
        hb.status_code == 200 and hb.json().get("ok") is True and status_after_hb.get("diag") == expected_diag,
        {"heartbeat_status": hb.status_code, "diag": status_after_hb.get("diag"), "expected": expected_diag},
    )

    # Post realistic synthetic userscript frame history.
    ticks = make_ticks(minutes=41, ticks_per_minute=3)  # 40 completed 1m candles + current candle.
    frames_payload = {
        "session": "qa-bridge-40m",
        "ws_url": "wss://po.example/socket.io/?EIO=4&transport=websocket",
        "current_asset": "EURUSD_otc",
        "ticks": ticks,
    }
    frames = req("POST", f"{backend}/api/bridge/frames", json=frames_payload)
    frames_body = frames.json() if frames.headers.get("content-type", "").startswith("application/json") else {"raw": frames.text[:500]}
    record("frames_post_40m", frames.status_code == 200 and frames_body.get("ok") is True and frames_body.get("accepted") == len(ticks), {"status": frames.status_code, "body": frames_body, "posted_ticks": len(ticks)})

    time.sleep(1.0)
    bridge_status = req("GET", f"{backend}/api/bridge/status").json()
    candles = req("GET", f"{backend}/api/candles/EURUSD_otc?limit=100").json()
    state_after = req("GET", f"{backend}/api/state").json()
    signals = req("GET", f"{backend}/api/signals?asset=EURUSD_otc&limit=5").json()

    tick_delta = bridge_status.get("total_ticks", 0) - before_ticks
    signal_delta = state_after.get("bridge", {}).get("total_signals", 0) - before_signals
    record(
        "bridge_mode_and_ticks",
        bridge_status.get("mode") == "BRIDGE" and tick_delta >= len(ticks),
        {"mode": bridge_status.get("mode"), "status": bridge_status.get("status"), "tick_delta": tick_delta, "total_ticks": bridge_status.get("total_ticks")},
    )
    record(
        "candles_built_from_ticks",
        candles.get("count", 0) >= 40,
        {"count": candles.get("count"), "current_present": candles.get("current") is not None},
    )

    valid_signal_shape = False
    if signals.get("signals"):
        s = signals["signals"][0]
        valid_signal_shape = (
            s.get("direction") in {"UP", "DOWN", "WAIT"}
            and isinstance(s.get("confidence"), int)
            and 0 <= s.get("confidence", -1) <= 100
            and s.get("tier") in {"PREMIUM", "HIGH", "MEDIUM", "REJECT"}
        )
    record(
        "signals_after_40m_required_outcome",
        signal_delta > 0 and signals.get("count", 0) > 0 and valid_signal_shape,
        {"signal_delta": signal_delta, "state_total_signals_before": before_signals, "state_total_signals_after": state_after.get("bridge", {}).get("total_signals"), "api_signal_count": signals.get("count"), "first_signal": signals.get("signals", [None])[0] if signals.get("signals") else None},
    )

    # Store raw evidence.
    results.update({
        "state_after": state_after,
        "bridge_status_after": bridge_status,
        "candles_after": {"count": candles.get("count"), "first": candles.get("candles", [None])[0] if candles.get("candles") else None, "last": candles.get("candles", [None])[-1] if candles.get("candles") else None, "current": candles.get("current")},
        "signals_after": signals,
        "before_ticks": before_ticks,
        "before_signals": before_signals,
        "tick_delta": tick_delta,
        "signal_delta": signal_delta,
    })

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(results, indent=2, sort_keys=True))
    print(f"Wrote {OUT}")

    # Exit non-zero if the exact required outcome failed.
    required = [c for c in results["checks"] if c["name"] == "signals_after_40m_required_outcome"][0]["passed"]
    return 0 if required else 2


if __name__ == "__main__":
    raise SystemExit(main())