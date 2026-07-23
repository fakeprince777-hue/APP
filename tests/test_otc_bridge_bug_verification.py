#!/usr/bin/env python3
"""Focused verification for OTC Signal Bridge dashboard/tick bug.

Checks:
1) Served Tampermonkey userscript is v1.3.1 and contains the crash/parser/DOM fixes.
2) Bridge frames endpoint accepts mixed valid+invalid batches and generates signals after
   40+ minutes of EURUSD_otc ticks.
3) Frontend connection indicator component exists and is wired into Dashboard.jsx.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from pathlib import Path

import requests


APP = Path("/app")
FRONTEND_ENV = APP / "frontend" / ".env"
COMPONENT = APP / "frontend" / "src" / "components" / "BridgeIndicator.jsx"
DASHBOARD = APP / "frontend" / "src" / "pages" / "Dashboard.jsx"


def read_frontend_backend_url() -> str:
    for line in FRONTEND_ENV.read_text().splitlines():
        if line.startswith("REACT_APP_BACKEND_URL="):
            return line.split("=", 1)[1].strip().strip('"').rstrip("/")
    return os.environ.get("REACT_APP_BACKEND_URL", "http://localhost:8001").rstrip("/")


BASE = read_frontend_backend_url()
API = BASE + "/api"


def assert_true(cond: bool, msg: str):
    if not cond:
        raise AssertionError(msg)


def get_json(path: str) -> dict:
    r = requests.get(API + path, timeout=20)
    r.raise_for_status()
    return r.json()


def verify_userscript() -> dict:
    url = API + "/bridge/userscript.user.js"
    r = requests.get(url, timeout=20)
    r.raise_for_status()
    script = r.text

    markers = {
        "version_meta": "// @version      1.3.1" in script,
        "overlay_header": "OTC SIGNAL BRIDGE v1.3.1" in script,
        "sanitizeTicks": "function sanitizeTicks" in script,
        "bruteExtract": "function bruteExtract" in script,
        "setError": "const setError" in script,
        "old_slice_call_absent": "debugSample(url, text.slice(0, 400))" not in script,
        "engine_io_comment": "Engine.IO v4" in script,
        "eio_v4_regex": "text.match(/^\\d+(?:\\/[^,]*,)?/)" in script,
    }
    for name, ok in markers.items():
        assert_true(ok, f"userscript marker failed: {name}")

    # Prove the regex semantics accept both Engine.IO v4 single-prefix and Socket.IO event frames.
    prefix_re = re.compile(r"^\d+(?:/[^,]*,)?")
    sample_frames = [
        '4["updateStream",[["EURUSD_otc",1720000000,1.12345]]]',
        '42["updateStream",[["EURUSD_otc",1720000060,1.12355]]]',
        '4/market,["updateStream",[["EURUSD_otc",1720000120,1.12365]]]',
    ]
    parsed_events = []
    for frame in sample_frames:
        payload = prefix_re.sub("", frame, count=1)
        parsed = json.loads(payload)
        parsed_events.append(parsed[0])
    assert_true(parsed_events == ["updateStream", "updateStream", "updateStream"], "EIO v4 parse simulation failed")

    m = re.search(r"setInterval\(\(\) => \{(?P<body>.*?)\n\s*\}, 400\);", script, re.S)
    assert_true(m is not None, "400ms DOM polling interval not found")
    dom_body = m.group("body")
    assert_true(
        "if (state.lastDomPrice === price && state.lastDomAsset === asset) return;" not in dom_body,
        "old DOM unchanged-price skip guard is still active",
    )
    assert_true("state.buffer.push({ asset, ts: Date.now(), price });" in dom_body, "DOM poll does not push ticks")
    assert_true("Always push" in dom_body, "DOM polling always-push comment missing")

    return {"url": url, "length": len(script), "markers": markers}


def build_ticks(base_ms: int, minutes: int = 42) -> list[dict]:
    ticks: list[dict] = []
    base_price = 1.10000
    for minute in range(minutes):
        # Three realistic intra-minute ticks; gradual trend + small oscillation creates real OHLC candles.
        for offset_ms, wiggle in ((1_000, -0.00003), (22_000, 0.00005), (51_000, 0.00001)):
            price = base_price + minute * 0.00018 + math.sin(minute / 4.0) * 0.00007 + wiggle
            ticks.append({"asset": "EURUSD_otc", "ts": base_ms + minute * 60_000 + offset_ms, "price": round(price, 6)})
    return ticks


def verify_bridge_frames() -> dict:
    # Stop demo simulator if running so total_signals growth is attributable to this bridge POST test.
    try:
        requests.post(API + "/simulator/stop", timeout=20)
    except Exception:
        pass

    before = get_json("/state")
    before_signals = int(before.get("bridge", {}).get("total_signals") or 0)
    before_ticks = int(before.get("bridge", {}).get("total_ticks") or 0)

    candles = get_json("/candles/EURUSD_otc?limit=1")
    current = candles.get("current") or {}
    current_open = int(current.get("open_time") or 0)
    now_aligned = int(time.time() * 1000) // 60_000 * 60_000
    base_ms = max(now_aligned + 60_000, current_open + 60_000)

    valid_ticks = build_ticks(base_ms, minutes=42)
    accepted_total = 0
    rejected_total = 0
    responses = []
    for i in range(0, len(valid_ticks), 24):
        chunk = valid_ticks[i : i + 24]
        mixed = chunk + [
            {"asset": "", "ts": base_ms, "price": 1.1},
            {"asset": "EURUSD_otc", "ts": base_ms, "price": 0},
            {"asset": "EURUSD_otc", "ts": "bad-ts", "price": "bad-price"},
            {"ts": base_ms, "price": 1.1},
        ]
        payload = {
            "session": "qa-bridge-v131",
            "ws_url": "mocked://pocketoption-eio-v4",  # MOCKED external PO websocket; direct POST simulates userscript.
            "current_asset": "EURUSD_otc",
            "ticks": mixed,
        }
        r = requests.post(API + "/bridge/frames", json=payload, timeout=30)
        assert_true(r.status_code == 200, f"frames endpoint returned {r.status_code}: {r.text[:300]}")
        data = r.json()
        responses.append(data)
        accepted_total += int(data.get("accepted") or 0)
        rejected_total += int(data.get("rejected") or 0)
        assert_true(int(data.get("rejected") or 0) >= 1, "mixed batch did not report rejected ticks")

    time.sleep(0.75)
    after = get_json("/state")
    bridge = after.get("bridge", {})
    after_signals = int(bridge.get("total_signals") or 0)
    after_ticks = int(bridge.get("total_ticks") or 0)
    status = requests.get(API + "/bridge/status", timeout=20).json()

    assert_true(accepted_total == len(valid_ticks), f"accepted {accepted_total}, expected {len(valid_ticks)}")
    assert_true(rejected_total >= 4, f"expected rejects from mixed batches, got {rejected_total}")
    assert_true(after_ticks >= before_ticks + accepted_total, "bridge total_ticks did not increase by accepted ticks")
    assert_true(after_signals > before_signals, f"total_signals did not increment: before={before_signals}, after={after_signals}")
    assert_true(status.get("status") == "live", f"bridge status not live after fresh ticks: {status}")

    return {
        "base_ms": base_ms,
        "accepted_total": accepted_total,
        "rejected_total": rejected_total,
        "before_signals": before_signals,
        "after_signals": after_signals,
        "before_ticks": before_ticks,
        "after_ticks": after_ticks,
        "bridge_status": status,
        "responses_sample": responses[:2],
    }


def verify_frontend_indicator_code() -> dict:
    assert_true(COMPONENT.exists(), "BridgeIndicator.jsx does not exist")
    comp = COMPONENT.read_text()
    dash = DASHBOARD.read_text()
    checks = {
        "data_testid": 'data-testid="bridge-indicator"' in comp,
        "live_label": "BRIDGE LIVE" in comp,
        "stalled_label": "BRIDGE STALLED" in comp,
        "disconnected_label": "DISCONNECTED" in comp,
        "rate_display": "/s" in comp,
        "imported": 'import BridgeIndicator from "../components/BridgeIndicator"' in dash,
        "rendered": "<BridgeIndicator state={state} tickCount={tickCount} />" in dash,
    }
    for name, ok in checks.items():
        assert_true(ok, f"frontend indicator check failed: {name}")
    return checks


def main() -> int:
    result = {"base": BASE}
    result["health"] = get_json("/")
    result["userscript"] = verify_userscript()
    result["bridge_frames"] = verify_bridge_frames()
    result["frontend_indicator_code"] = verify_frontend_indicator_code()
    print(json.dumps({"ok": True, "result": result}, indent=2, sort_keys=True))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())