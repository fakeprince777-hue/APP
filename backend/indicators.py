"""Technical indicators — implemented from scratch (no TA-Lib).

All functions accept a list of floats (or list of candles) and return either the
final indicator value or the full array. Designed for incremental live use, so
each call re-computes on the tail window we already keep in memory.
"""
from __future__ import annotations

from typing import List, Optional, Tuple
import math


def ema(values: List[float], period: int) -> List[Optional[float]]:
    if not values:
        return []
    k = 2 / (period + 1)
    out: List[Optional[float]] = [None] * len(values)
    if len(values) < period:
        return out
    seed = sum(values[:period]) / period
    out[period - 1] = seed
    prev = seed
    for i in range(period, len(values)):
        prev = values[i] * k + prev * (1 - k)
        out[i] = prev
    return out


def sma(values: List[float], period: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(values)
    if len(values) < period:
        return out
    s = sum(values[:period])
    out[period - 1] = s / period
    for i in range(period, len(values)):
        s += values[i] - values[i - period]
        out[i] = s / period
    return out


def wma(values: List[float], period: int) -> List[Optional[float]]:
    out: List[Optional[float]] = [None] * len(values)
    denom = period * (period + 1) / 2
    for i in range(period - 1, len(values)):
        window = values[i - period + 1: i + 1]
        acc = sum(v * (idx + 1) for idx, v in enumerate(window))
        out[i] = acc / denom
    return out


def hma(values: List[float], period: int) -> List[Optional[float]]:
    """Hull Moving Average = WMA(2*WMA(n/2) - WMA(n), sqrt(n))"""
    if period < 2 or len(values) < period:
        return [None] * len(values)
    half = max(1, period // 2)
    sqrt_p = max(1, int(math.sqrt(period)))
    wma_half = wma(values, half)
    wma_full = wma(values, period)
    raw = [
        (2 * (wma_half[i] or 0) - (wma_full[i] or 0)) if wma_half[i] is not None and wma_full[i] is not None else None
        for i in range(len(values))
    ]
    clean = [v if v is not None else 0.0 for v in raw]
    result = wma(clean, sqrt_p)
    # mask early Nones
    for i in range(len(result)):
        if raw[i] is None:
            result[i] = None
    return result


def rsi_wilder(closes: List[float], period: int = 14) -> List[Optional[float]]:
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    if n <= period:
        return out
    gains = 0.0
    losses = 0.0
    for i in range(1, period + 1):
        delta = closes[i] - closes[i - 1]
        if delta > 0:
            gains += delta
        else:
            losses += -delta
    avg_gain = gains / period
    avg_loss = losses / period
    rs = avg_gain / avg_loss if avg_loss != 0 else float("inf")
    out[period] = 100 - (100 / (1 + rs)) if avg_loss != 0 else 100.0
    for i in range(period + 1, n):
        delta = closes[i] - closes[i - 1]
        gain = max(delta, 0)
        loss = max(-delta, 0)
        avg_gain = (avg_gain * (period - 1) + gain) / period
        avg_loss = (avg_loss * (period - 1) + loss) / period
        if avg_loss == 0:
            out[i] = 100.0
        else:
            rs = avg_gain / avg_loss
            out[i] = 100 - (100 / (1 + rs))
    return out


def macd(closes: List[float], fast: int = 12, slow: int = 26, signal: int = 9) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
    ema_fast = ema(closes, fast)
    ema_slow = ema(closes, slow)
    macd_line: List[Optional[float]] = [None] * len(closes)
    for i in range(len(closes)):
        if ema_fast[i] is not None and ema_slow[i] is not None:
            macd_line[i] = ema_fast[i] - ema_slow[i]
    # signal line = EMA(macd_line) skipping Nones
    valid_from = next((i for i, v in enumerate(macd_line) if v is not None), None)
    signal_line: List[Optional[float]] = [None] * len(closes)
    if valid_from is not None:
        tail = [macd_line[i] for i in range(valid_from, len(macd_line))]
        e = ema([v or 0.0 for v in tail], signal)
        for j, val in enumerate(e):
            signal_line[valid_from + j] = val
    hist: List[Optional[float]] = [None] * len(closes)
    for i in range(len(closes)):
        if macd_line[i] is not None and signal_line[i] is not None:
            hist[i] = macd_line[i] - signal_line[i]
    return macd_line, signal_line, hist


def stoch_rsi(closes: List[float], rsi_period: int = 14, stoch_period: int = 14, k: int = 3, d: int = 3) -> Tuple[List[Optional[float]], List[Optional[float]]]:
    r = rsi_wilder(closes, rsi_period)
    n = len(closes)
    raw = [None] * n
    for i in range(stoch_period - 1, n):
        window = [r[j] for j in range(i - stoch_period + 1, i + 1) if r[j] is not None]
        if len(window) < stoch_period:
            continue
        hi = max(window)
        lo = min(window)
        rng = hi - lo
        raw[i] = ((r[i] - lo) / rng * 100) if rng > 1e-9 else 50.0
    k_line: List[Optional[float]] = [None] * n
    for i in range(k - 1, n):
        window = [raw[j] for j in range(i - k + 1, i + 1) if raw[j] is not None]
        if len(window) == k:
            k_line[i] = sum(window) / k
    d_line: List[Optional[float]] = [None] * n
    for i in range(d - 1, n):
        window = [k_line[j] for j in range(i - d + 1, i + 1) if k_line[j] is not None]
        if len(window) == d:
            d_line[i] = sum(window) / d
    return k_line, d_line


def true_range(candles: List[dict]) -> List[float]:
    tr: List[float] = []
    for i, c in enumerate(candles):
        if i == 0:
            tr.append(c["high"] - c["low"])
        else:
            prev_close = candles[i - 1]["close"]
            tr.append(max(
                c["high"] - c["low"],
                abs(c["high"] - prev_close),
                abs(c["low"] - prev_close),
            ))
    return tr


def atr(candles: List[dict], period: int = 14) -> List[Optional[float]]:
    tr = true_range(candles)
    n = len(candles)
    out: List[Optional[float]] = [None] * n
    if n < period:
        return out
    seed = sum(tr[:period]) / period
    out[period - 1] = seed
    prev = seed
    for i in range(period, n):
        prev = (prev * (period - 1) + tr[i]) / period
        out[i] = prev
    return out


def bollinger(closes: List[float], period: int = 20, mult: float = 2.0) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
    m = sma(closes, period)
    n = len(closes)
    upper: List[Optional[float]] = [None] * n
    lower: List[Optional[float]] = [None] * n
    width: List[Optional[float]] = [None] * n
    for i in range(period - 1, n):
        window = closes[i - period + 1: i + 1]
        mean = m[i]
        var = sum((x - mean) ** 2 for x in window) / period
        sd = math.sqrt(var)
        upper[i] = mean + mult * sd
        lower[i] = mean - mult * sd
        width[i] = (upper[i] - lower[i]) / mean if mean else 0
    return m, upper, lower, width


def keltner(candles: List[dict], period: int = 20, mult: float = 1.5) -> Tuple[List[Optional[float]], List[Optional[float]], List[Optional[float]]]:
    closes = [c["close"] for c in candles]
    mid = ema(closes, period)
    a = atr(candles, period)
    n = len(candles)
    upper: List[Optional[float]] = [None] * n
    lower: List[Optional[float]] = [None] * n
    for i in range(n):
        if mid[i] is not None and a[i] is not None:
            upper[i] = mid[i] + mult * a[i]
            lower[i] = mid[i] - mult * a[i]
    return mid, upper, lower


def supertrend(candles: List[dict], period: int = 10, mult: float = 3.0) -> Tuple[List[Optional[float]], List[Optional[int]]]:
    """Returns supertrend line and direction (+1 up, -1 down)."""
    n = len(candles)
    a = atr(candles, period)
    up: List[Optional[float]] = [None] * n
    dn: List[Optional[float]] = [None] * n
    st: List[Optional[float]] = [None] * n
    direction: List[Optional[int]] = [None] * n
    for i in range(n):
        if a[i] is None:
            continue
        hl2 = (candles[i]["high"] + candles[i]["low"]) / 2
        basic_up = hl2 + mult * a[i]
        basic_dn = hl2 - mult * a[i]
        prev_up = up[i - 1] if i > 0 and up[i - 1] is not None else basic_up
        prev_dn = dn[i - 1] if i > 0 and dn[i - 1] is not None else basic_dn
        up[i] = min(basic_up, prev_up) if candles[i - 1]["close"] < prev_up else basic_up
        dn[i] = max(basic_dn, prev_dn) if candles[i - 1]["close"] > prev_dn else basic_dn
        prev_dir = direction[i - 1] if i > 0 and direction[i - 1] is not None else 1
        if prev_dir == 1 and candles[i]["close"] < dn[i]:
            direction[i] = -1
        elif prev_dir == -1 and candles[i]["close"] > up[i]:
            direction[i] = 1
        else:
            direction[i] = prev_dir
        st[i] = dn[i] if direction[i] == 1 else up[i]
    return st, direction


def momentum(closes: List[float], period: int = 10) -> List[Optional[float]]:
    n = len(closes)
    out: List[Optional[float]] = [None] * n
    for i in range(period, n):
        out[i] = closes[i] - closes[i - period]
    return out


def slope(values: List[Optional[float]], lookback: int = 5) -> Optional[float]:
    tail = [v for v in values[-lookback:] if v is not None]
    if len(tail) < 2:
        return None
    return (tail[-1] - tail[0]) / max(len(tail) - 1, 1)


def percentile(values: List[Optional[float]], sample: float) -> Optional[float]:
    """Return 0..1 percentile of `sample` inside historical `values` (skipping None)."""
    clean = sorted(v for v in values if v is not None)
    if not clean:
        return None
    below = sum(1 for v in clean if v <= sample)
    return below / len(clean)


def adx_like(candles: List[dict], period: int = 14) -> Optional[float]:
    """Simplified directional strength for regime classification (0..100)."""
    if len(candles) < period + 1:
        return None
    plus_dm: List[float] = []
    minus_dm: List[float] = []
    for i in range(1, len(candles)):
        up_move = candles[i]["high"] - candles[i - 1]["high"]
        dn_move = candles[i - 1]["low"] - candles[i]["low"]
        plus_dm.append(up_move if up_move > dn_move and up_move > 0 else 0)
        minus_dm.append(dn_move if dn_move > up_move and dn_move > 0 else 0)
    tr = true_range(candles)[1:]
    if len(tr) < period:
        return None
    smooth_tr = sum(tr[-period:])
    smooth_pdm = sum(plus_dm[-period:])
    smooth_mdm = sum(minus_dm[-period:])
    if smooth_tr == 0:
        return 0.0
    pdi = 100 * smooth_pdm / smooth_tr
    mdi = 100 * smooth_mdm / smooth_tr
    dx = 100 * abs(pdi - mdi) / (pdi + mdi) if (pdi + mdi) else 0
    return dx


def swing_points(candles: List[dict], lookback: int = 3) -> Tuple[List[int], List[int]]:
    """Return indices of pivot highs and pivot lows using a symmetric window."""
    highs: List[int] = []
    lows: List[int] = []
    for i in range(lookback, len(candles) - lookback):
        window = candles[i - lookback: i + lookback + 1]
        c = candles[i]
        if c["high"] == max(w["high"] for w in window):
            highs.append(i)
        if c["low"] == min(w["low"] for w in window):
            lows.append(i)
    return highs, lows
