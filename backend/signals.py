"""Signal engine: regime detection, layered validation, and confidence scoring.

Consumes rolling candles for an asset, produces a Signal or None.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from typing import Dict, List, Optional
from datetime import datetime, timezone
import uuid

from indicators import (
    ema, hma, rsi_wilder, macd, stoch_rsi, atr, bollinger, keltner,
    supertrend, momentum, adx_like, swing_points, slope, percentile,
)

REGIMES = {
    "TREND_BULL": "Trending Bullish",
    "TREND_BEAR": "Trending Bearish",
    "RANGE_LOW": "Ranging Low Volatility",
    "RANGE_HIGH": "Ranging High Volatility",
    "EXPANSION": "Expansion Breakout",
    "COMPRESSION": "Compression / Squeeze",
}


@dataclass
class SignalReason:
    passed: List[str] = field(default_factory=list)
    failed: List[str] = field(default_factory=list)


@dataclass
class Signal:
    signal_id: str
    asset: str
    direction: str  # UP | DOWN | WAIT
    confidence: int
    tier: str      # PREMIUM | HIGH | MEDIUM | REJECT
    generated_at: int  # epoch ms
    entry_time: int
    expiry_time: int
    candle_open_time: int
    candle_close_time: int
    entry_price: float
    current_price: float
    expected_volatility: float
    regime: str
    reason: str
    data_quality: int
    indicators: Dict[str, float]
    passed: List[str] = field(default_factory=list)
    failed: List[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return asdict(self)


def _last(lst: List) -> Optional[float]:
    for v in reversed(lst):
        if v is not None:
            return v
    return None


def classify_regime(candles: List[dict], closes: List[float]) -> str:
    if len(candles) < 30:
        return "RANGE_LOW"
    a = atr(candles, 14)
    _m, up, lo, bw = bollinger(closes, 20, 2.0)
    e20 = ema(closes, 20)
    dx = adx_like(candles, 14) or 0

    atr_now = _last(a)
    bw_now = _last(bw)
    slope20 = slope(e20, 8) or 0

    # Percentile references over last 200 bars
    atr_ref = a[-200:] if len(a) >= 20 else a
    bw_ref = bw[-200:] if len(bw) >= 20 else bw
    atr_p = percentile(atr_ref, atr_now) if atr_now is not None else None
    bw_p = percentile(bw_ref, bw_now) if bw_now is not None else None

    trending = dx >= 22
    expansion = (bw_p or 0) >= 0.85 and (atr_p or 0) >= 0.75
    compression = (bw_p or 0) <= 0.20 and (atr_p or 0) <= 0.35

    if expansion:
        return "EXPANSION"
    if compression:
        return "COMPRESSION"
    if trending:
        return "TREND_BULL" if slope20 > 0 else "TREND_BEAR"
    if (atr_p or 0) >= 0.6:
        return "RANGE_HIGH"
    return "RANGE_LOW"


class SignalEngine:
    """Evaluate the latest completed candle for a single asset and produce a Signal."""

    def evaluate(self, asset: str, candles: List[dict], min_candles: int = 15) -> Optional[Signal]:
        if len(candles) < min_candles:
            return None
        # Only evaluate on closed candles: caller passes closed-list (last item is the just-closed candle)
        closes = [c["close"] for c in candles]
        highs = [c["high"] for c in candles]
        lows = [c["low"] for c in candles]

        e5 = ema(closes, 5)
        e9 = ema(closes, 9)
        e10 = ema(closes, 10)
        e20 = ema(closes, 20)
        e50 = ema(closes, 50)
        e100 = ema(closes, 100)
        hma21 = hma(closes, 21)
        st_line, st_dir = supertrend(candles, 10, 3.0)
        r = rsi_wilder(closes, 14)
        macd_line, macd_sig, macd_hist = macd(closes, 12, 26, 9)
        srsi_k, srsi_d = stoch_rsi(closes, 14, 14, 3, 3)
        a = atr(candles, 14)
        _m, bb_up, bb_lo, bb_width = bollinger(closes, 20, 2.0)
        mid, kc_up, kc_lo = keltner(candles, 20, 1.5)
        mom = momentum(closes, 10)

        last = candles[-1]
        prev = candles[-2]
        prev2 = candles[-3] if len(candles) >= 3 else prev

        # Latest values
        v_e5 = _last(e5); v_e9 = _last(e9); v_e10 = _last(e10)
        v_e20 = _last(e20); v_e50 = _last(e50); v_e100 = _last(e100)
        v_hma = _last(hma21); v_r = _last(r) or 50
        v_macd = _last(macd_line) or 0; v_macd_sig = _last(macd_sig) or 0; v_hist = _last(macd_hist) or 0
        v_srsi_k = _last(srsi_k) or 50; v_srsi_d = _last(srsi_d) or 50
        v_atr = _last(a) or 0
        v_bw = _last(bb_width) or 0
        v_mom = _last(mom) or 0
        v_stdir = _last(st_dir) or 0

        if None in (v_e5, v_e10):
            return None

        # Regime
        regime_key = classify_regime(candles, closes)
        regime = REGIMES[regime_key]

        # Primary trend anchors for 1-min OTC scalping: EMA5 vs EMA10 (fast).
        # EMA20/50/100 confirm the higher-timeframe context when available.
        long_ok_up = (v_e20 is None) or (v_e10 >= v_e20)
        long_ok_dn = (v_e20 is None) or (v_e10 <= v_e20)
        bullish_trend = v_e5 > v_e10 and long_ok_up and (slope(e10, 5) or 0) > 0
        bearish_trend = v_e5 < v_e10 and long_ok_dn and (slope(e10, 5) or 0) < 0

        direction = "WAIT"
        if bullish_trend and last["close"] > (v_e10 or 0):
            direction = "UP"
        elif bearish_trend and last["close"] < (v_e10 or 0):
            direction = "DOWN"

        reason = SignalReason()

        # ---------- LAYER 1: TREND ALIGNMENT (weight 30) ----------
        trend_score = 0
        if direction == "UP":
            if v_e5 > v_e10: trend_score += 8; reason.passed.append("EMA5>EMA10")
            else: reason.failed.append("EMA5<=EMA10")
            if (slope(e10, 5) or 0) > 0: trend_score += 6; reason.passed.append("EMA10 slope+")
            else: reason.failed.append("EMA10 slope flat/down")
            if v_stdir == 1: trend_score += 8; reason.passed.append("Supertrend bull")
            else: reason.failed.append("Supertrend bear")
            if v_hma is not None and v_hma < last["close"]: trend_score += 4; reason.passed.append("HMA21<price")
            if v_e20 is not None and v_e10 > v_e20: trend_score += 2; reason.passed.append("EMA10>EMA20")
            if v_e50 is not None and v_e20 is not None and v_e20 > v_e50: trend_score += 2; reason.passed.append("EMA20>EMA50")
            if v_e20 is None: trend_score += 2  # warmup credit
        elif direction == "DOWN":
            if v_e5 < v_e10: trend_score += 8; reason.passed.append("EMA5<EMA10")
            else: reason.failed.append("EMA5>=EMA10")
            if (slope(e10, 5) or 0) < 0: trend_score += 6; reason.passed.append("EMA10 slope-")
            else: reason.failed.append("EMA10 slope flat/up")
            if v_stdir == -1: trend_score += 8; reason.passed.append("Supertrend bear")
            else: reason.failed.append("Supertrend bull")
            if v_hma is not None and v_hma > last["close"]: trend_score += 4; reason.passed.append("HMA21>price")
            if v_e20 is not None and v_e10 < v_e20: trend_score += 2; reason.passed.append("EMA10<EMA20")
            if v_e50 is not None and v_e20 is not None and v_e20 < v_e50: trend_score += 2; reason.passed.append("EMA20<EMA50")
            if v_e20 is None: trend_score += 2  # warmup credit

        # ---------- LAYER 2: MOMENTUM (weight 20) ----------
        mom_score = 0
        if direction == "UP":
            if 50 <= v_r <= 72: mom_score += 6; reason.passed.append(f"RSI={v_r:.0f}")
            elif v_r > 72: reason.failed.append(f"RSI overbought {v_r:.0f}")
            else: reason.failed.append(f"RSI weak {v_r:.0f}")
            if v_hist > 0 and v_hist >= (macd_hist[-2] or 0): mom_score += 6; reason.passed.append("MACD hist rising+")
            elif v_hist > 0: mom_score += 3; reason.passed.append("MACD hist +")
            else: reason.failed.append("MACD hist -")
            if v_srsi_k > v_srsi_d and v_srsi_k < 92: mom_score += 4; reason.passed.append("StochRSI bull")
            elif v_srsi_k >= 92: reason.failed.append("StochRSI exhausted")
            if v_mom > 0: mom_score += 4; reason.passed.append("Momentum+")
        elif direction == "DOWN":
            if 28 <= v_r <= 50: mom_score += 6; reason.passed.append(f"RSI={v_r:.0f}")
            elif v_r < 28: reason.failed.append(f"RSI oversold {v_r:.0f}")
            else: reason.failed.append(f"RSI strong {v_r:.0f}")
            if v_hist < 0 and v_hist <= (macd_hist[-2] or 0): mom_score += 6; reason.passed.append("MACD hist falling-")
            elif v_hist < 0: mom_score += 3; reason.passed.append("MACD hist -")
            else: reason.failed.append("MACD hist +")
            if v_srsi_k < v_srsi_d and v_srsi_k > 8: mom_score += 4; reason.passed.append("StochRSI bear")
            elif v_srsi_k <= 8: reason.failed.append("StochRSI exhausted")
            if v_mom < 0: mom_score += 4; reason.passed.append("Momentum-")

        # ---------- LAYER 3: VOLATILITY (weight 15) ----------
        vol_score = 0
        a_ref = [x for x in a[-200:] if x is not None]
        bw_ref = [x for x in bb_width[-200:] if x is not None]
        atr_p = percentile(a_ref, v_atr) if a_ref else 0.5
        bw_p_now = percentile(bw_ref, v_bw) if bw_ref else 0.5
        if atr_p >= 0.30: vol_score += 6; reason.passed.append(f"ATR pct={atr_p:.2f}")
        else: reason.failed.append(f"ATR pct low {atr_p:.2f}")
        if bw_p_now >= 0.25: vol_score += 5; reason.passed.append(f"BW pct={bw_p_now:.2f}")
        else: reason.failed.append("BB width collapsed")
        # Reject if last candle has huge opposite wick
        body = abs(last["close"] - last["open"])
        upper_wick = last["high"] - max(last["close"], last["open"])
        lower_wick = min(last["close"], last["open"]) - last["low"]
        if direction == "UP" and upper_wick > 1.6 * max(body, 1e-9):
            reason.failed.append("Long upper wick")
        elif direction == "DOWN" and lower_wick > 1.6 * max(body, 1e-9):
            reason.failed.append("Long lower wick")
        else:
            vol_score += 4; reason.passed.append("Clean wick")

        # ---------- LAYER 4: STRUCTURE (weight 20) ----------
        struct_score = 0
        if direction == "UP":
            if last["close"] > (v_e20 or 0) and prev["close"] > (e20[-2] or 0):
                struct_score += 6; reason.passed.append("2 closes>EMA20")
            highs, lows = swing_points(candles[-40:], 3)
            if highs and lows:
                struct_score += 4; reason.passed.append("Swings clear")
            # BOS bullish: current high > last swing high
            if highs:
                last_swing_idx = highs[-1] + max(0, len(candles) - 40)
                if last["high"] > candles[last_swing_idx]["high"]:
                    struct_score += 6; reason.passed.append("BOS bull")
            if not (prev["low"] < prev2["low"] and prev["close"] > prev["open"]):
                struct_score += 4; reason.passed.append("No opposite sweep")
        elif direction == "DOWN":
            if last["close"] < (v_e20 or 0) and prev["close"] < (e20[-2] or 0):
                struct_score += 6; reason.passed.append("2 closes<EMA20")
            highs, lows = swing_points(candles[-40:], 3)
            if highs and lows:
                struct_score += 4; reason.passed.append("Swings clear")
            if lows:
                last_swing_idx = lows[-1] + max(0, len(candles) - 40)
                if last["low"] < candles[last_swing_idx]["low"]:
                    struct_score += 6; reason.passed.append("BOS bear")
            if not (prev["high"] > prev2["high"] and prev["close"] < prev["open"]):
                struct_score += 4; reason.passed.append("No opposite sweep")

        # ---------- DATA INTEGRITY & REGIME COMPAT ----------
        integrity = 10 if last.get("ok", True) else 0
        rsi_change = abs(v_r - (r[-2] or v_r))
        if rsi_change > 25:
            integrity -= 5; reason.failed.append(f"RSI shock {rsi_change:.0f}")
        atr_shock = v_atr / (sum([x for x in a[-30:-1] if x is not None]) / max(1, len([x for x in a[-30:-1] if x is not None])) or 1)
        if atr_shock > 3:
            integrity -= 3; reason.failed.append("ATR spike 3x")
        integrity = max(0, integrity)

        regime_score = 0
        if regime_key in ("TREND_BULL",) and direction == "UP":
            regime_score = 5; reason.passed.append("Regime aligned")
        elif regime_key in ("TREND_BEAR",) and direction == "DOWN":
            regime_score = 5; reason.passed.append("Regime aligned")
        elif regime_key == "EXPANSION" and direction != "WAIT":
            regime_score = 4; reason.passed.append("Breakout regime")
        elif regime_key in ("RANGE_LOW", "COMPRESSION"):
            regime_score = 1; reason.failed.append("Range/squeeze regime")
        else:
            regime_score = 2

        confidence = trend_score + mom_score + vol_score + struct_score + integrity + regime_score
        confidence = max(0, min(100, int(confidence)))

        passed_count = len(reason.passed)

        # Anti-noise: duplicate opposing wicks last 2 candles
        if direction == "UP":
            for c in (prev, prev2):
                b = abs(c["close"] - c["open"])
                uw = c["high"] - max(c["close"], c["open"])
                if uw > 2 * max(b, 1e-9):
                    reason.failed.append("Recent bearish wick")
                    confidence -= 6
        elif direction == "DOWN":
            for c in (prev, prev2):
                b = abs(c["close"] - c["open"])
                lw = min(c["close"], c["open"]) - c["low"]
                if lw > 2 * max(b, 1e-9):
                    reason.failed.append("Recent bullish wick")
                    confidence -= 6

        # Require at least 7 passed confirmations OR downgrade to WAIT
        if direction != "WAIT" and passed_count < 7:
            reason.failed.append(f"Only {passed_count} confirmations")
            direction = "WAIT"

        # Tier
        if direction == "WAIT" or confidence < 72:
            tier = "REJECT"
            final_dir = "WAIT"
        elif confidence >= 93:
            tier = "PREMIUM"; final_dir = direction
        elif confidence >= 85:
            tier = "HIGH"; final_dir = direction
        else:
            tier = "MEDIUM"; final_dir = direction

        candle_open_time = last["open_time"]
        candle_close_time = last["open_time"] + 60_000
        entry_time = candle_close_time  # next candle open
        expiry_time = entry_time + 60_000

        summary_parts = []
        if final_dir != "WAIT":
            summary_parts.extend(reason.passed[:6])
        else:
            summary_parts.extend(reason.failed[:4] or ["Insufficient confirmations"])
        summary = ", ".join(summary_parts)

        gen_ms = int(datetime.now(timezone.utc).timestamp() * 1000)

        signal = Signal(
            signal_id=f"{asset}-{candle_close_time}-{final_dir}-{uuid.uuid4().hex[:6]}",
            asset=asset,
            direction=final_dir,
            confidence=confidence,
            tier=tier,
            generated_at=gen_ms,
            entry_time=entry_time,
            expiry_time=expiry_time,
            candle_open_time=candle_open_time,
            candle_close_time=candle_close_time,
            entry_price=last["close"],
            current_price=last["close"],
            expected_volatility=round(v_atr, 6),
            regime=regime,
            reason=summary,
            data_quality=int(integrity * 10),
            indicators={
                "ema5": round(v_e5 or 0, 6),
                "ema10": round(v_e10 or 0, 6),
                "ema20": round(v_e20 or 0, 6),
                "ema50": round(v_e50 or 0, 6),
                "ema100": round(v_e100 or 0, 6),
                "rsi14": round(v_r, 2),
                "macd_hist": round(v_hist, 6),
                "atr14": round(v_atr, 6),
                "bb_width": round(v_bw, 6),
                "supertrend": v_stdir,
                "adx": round(adx_like(candles, 14) or 0, 2),
                "atr_pct": round(atr_p or 0, 2),
                "bw_pct": round(bw_p_now or 0, 2),
            },
            passed=reason.passed,
            failed=reason.failed,
        )
        return signal
