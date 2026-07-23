"""Scanner + speed + WS tests for iteration 7."""
import os
import time
import json
import asyncio
import pytest
import requests

try:
    import websockets
except ImportError:  # graceful skip if lib missing
    websockets = None

BASE_URL = os.environ.get("REACT_APP_BACKEND_URL", "https://tick-analyzer-2.preview.emergentagent.com").rstrip("/")
API = f"{BASE_URL}/api"

TIER_RANK = {"PREMIUM": 4, "HIGH": 3, "MEDIUM": 2, "REJECT": 1, "WARMUP": 0}


# ---------- fixtures ----------
@pytest.fixture(scope="module", autouse=True)
def _boot_sim():
    """Stop then start simulator with 8 assets before tests run."""
    requests.post(f"{API}/simulator/stop", timeout=10)
    time.sleep(0.5)
    r = requests.post(f"{API}/simulator/start?count=8", timeout=60)
    assert r.status_code == 200, r.text
    data = r.json()
    assert data.get("ok") is True
    assert len(data.get("assets", [])) == 8
    # give simulator a moment
    time.sleep(2)
    yield
    # keep simulator running for downstream tests


# ---------- /api/scanner shape ----------
class TestScannerShape:
    def test_scanner_returns_200_and_rows(self):
        r = requests.get(f"{API}/scanner", timeout=15)
        assert r.status_code == 200
        data = r.json()
        assert "count" in data and "rows" in data
        assert isinstance(data["rows"], list)
        assert data["count"] >= 8, f"expected >=8 assets, got {data['count']}"

    def test_scanner_row_schema(self):
        r = requests.get(f"{API}/scanner", timeout=15)
        rows = r.json()["rows"]
        required = {"asset", "direction", "confidence", "tier", "candles",
                    "regime", "reason", "last_price", "entry_time",
                    "expiry_time", "generated_at"}
        for row in rows:
            missing = required - set(row.keys())
            assert not missing, f"row {row.get('asset')} missing {missing}"
            assert row["direction"] in ("UP", "DOWN", "WAIT")
            assert row["tier"] in ("PREMIUM", "HIGH", "MEDIUM", "REJECT", "WARMUP")
            assert 0 <= row["confidence"] <= 100

    def test_scanner_sort_order(self):
        """Rows sorted by tier priority then confidence desc."""
        r = requests.get(f"{API}/scanner", timeout=15)
        rows = r.json()["rows"]
        assert len(rows) >= 2
        for i in range(len(rows) - 1):
            a, b = rows[i], rows[i + 1]
            ta, tb = TIER_RANK.get(a["tier"], -1), TIER_RANK.get(b["tier"], -1)
            assert ta >= tb, f"row {i} tier {a['tier']} < row {i+1} tier {b['tier']}"
            if ta == tb:
                assert a["confidence"] >= b["confidence"], (
                    f"row {i} conf {a['confidence']} < row {i+1} conf {b['confidence']}"
                )


# ---------- FASTER: signal engine fires from fewer candles ----------
class TestSpeed:
    def test_after_warmup_non_warmup_tiers(self):
        """After 120min warmup all 8 assets should be beyond WARMUP tier."""
        r = requests.get(f"{API}/scanner", timeout=15)
        rows = r.json()["rows"]
        non_warmup = [row for row in rows if row["tier"] != "WARMUP"]
        assert len(non_warmup) >= 8, (
            f"only {len(non_warmup)} non-warmup rows out of {len(rows)}"
        )
        for row in non_warmup:
            assert row["tier"] in ("PREMIUM", "HIGH", "MEDIUM", "REJECT")
            assert row["candles"] >= 15


# ---------- Static file inspection ----------
class TestSignalsSource:
    signals_path = "/app/backend/signals.py"

    def _read(self):
        with open(self.signals_path, "r") as f:
            return f.read()

    def test_ema5_and_ema10_anchors_present(self):
        src = self._read()
        assert "e5 = ema(closes, 5)" in src
        assert "e10 = ema(closes, 10)" in src
        assert "EMA5>EMA10" in src or "EMA5<EMA10" in src

    def test_min_candles_15(self):
        """Acceptance criteria: min_candles default = 15."""
        src = self._read()
        assert "min_candles: int = 15" in src, (
            "signals.py still has min_candles != 15 — speed target not met"
        )
        # Explicitly confirm the old 25 default is gone.
        assert "min_candles: int = 25" not in src, (
            "signals.py still contains legacy min_candles=25"
        )


# ---------- Unit test: SignalEngine.evaluate must not drop 15-24 candle window ----------
class TestSignalEngine1524Candles:
    """Regression: with 15-24 candles, evaluate() should NOT return None *because of*
    the min_candles gate. Previously default was 25 which silently dropped the row."""

    def _make_candles(self, n: int, start_ts: int = 1_700_000_000_000):
        # Build synthetic OHLCV bars with a mild uptrend so evaluate has data to work on.
        import random
        random.seed(42)
        candles = []
        price = 1.1000
        ts = start_ts
        for i in range(n):
            o = price
            c = price + random.uniform(-0.0005, 0.0008)
            h = max(o, c) + random.uniform(0, 0.0003)
            l = min(o, c) - random.uniform(0, 0.0003)
            candles.append({
                "open": round(o, 5),
                "high": round(h, 5),
                "low": round(l, 5),
                "close": round(c, 5),
                "volume": 100 + i,
                "open_time": ts,
                "close_time": ts + 60_000,
            })
            price = c
            ts += 60_000
        return candles

    def test_evaluate_returns_signal_for_15_to_24_candles(self):
        import sys
        sys.path.insert(0, "/app/backend")
        from signals import SignalEngine  # noqa

        engine = SignalEngine()
        for n in (15, 18, 20, 24):
            candles = self._make_candles(n)
            sig = engine.evaluate("TEST_OTC", candles)
            assert sig is not None, (
                f"SignalEngine.evaluate returned None for {n} candles — "
                "min_candles gate is still >{n}"
            )
            assert sig.tier in ("PREMIUM", "HIGH", "MEDIUM", "REJECT"), sig.tier
            assert sig.direction in ("UP", "DOWN", "WAIT")

    def test_evaluate_still_rejects_below_15(self):
        import sys
        sys.path.insert(0, "/app/backend")
        from signals import SignalEngine  # noqa

        engine = SignalEngine()
        for n in (0, 5, 10, 14):
            candles = self._make_candles(n)
            sig = engine.evaluate("TEST_OTC", candles)
            assert sig is None, (
                f"SignalEngine.evaluate should reject {n} candles (<15) but returned {sig}"
            )


# ---------- WebSocket periodic scanner broadcasts ----------
class TestWebSocketScanner:
    @pytest.mark.skipif(websockets is None, reason="websockets lib not installed")
    def test_ws_broadcasts_scanner_frame(self):
        ws_url = BASE_URL.replace("https://", "wss://").replace("http://", "ws://") + "/api/ws"

        async def _run():
            got_scanner = False
            scanner_payload = None
            try:
                async with websockets.connect(ws_url, open_timeout=10) as ws:
                    deadline = time.time() + 8  # wait up to 8s
                    while time.time() < deadline:
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=5)
                        except asyncio.TimeoutError:
                            continue
                        try:
                            msg = json.loads(raw)
                        except Exception:
                            continue
                        if msg.get("type") == "scanner":
                            got_scanner = True
                            scanner_payload = msg.get("scanner")
                            break
            except Exception as e:
                pytest.fail(f"websocket error: {e}")
            return got_scanner, scanner_payload

        got, payload = asyncio.run(_run())
        assert got, "no 'scanner' typed frame received within 8s"
        assert payload and "rows" in payload
        assert len(payload["rows"]) >= 8
