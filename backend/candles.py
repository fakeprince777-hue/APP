"""1-minute candle reconstruction from raw ticks.

Handles:
- Deduplication of identical ticks at the same millisecond
- Out-of-order arrivals (accepts within current or previous minute)
- Automatic candle rollover when the minute changes
- Rolling in-memory cache per asset
"""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from typing import Dict, Deque, List, Optional
import time


CANDLE_MS = 60_000


@dataclass
class Candle:
    open_time: int  # epoch ms aligned to minute
    open: float
    high: float
    low: float
    close: float
    volume: int = 0
    ticks: int = 0
    ok: bool = True  # data integrity flag

    @property
    def close_time(self) -> int:
        return self.open_time + CANDLE_MS

    def to_dict(self) -> dict:
        return {
            "open_time": self.open_time,
            "close_time": self.close_time,
            "open": self.open,
            "high": self.high,
            "low": self.low,
            "close": self.close,
            "volume": self.volume,
            "ticks": self.ticks,
            "ok": self.ok,
        }


@dataclass
class AssetState:
    symbol: str
    candles: Deque[Candle] = field(default_factory=lambda: deque(maxlen=2000))
    current: Optional[Candle] = None
    last_tick_ts: int = 0
    last_tick_price: float = 0.0
    tick_count: int = 0
    last_frame_local_ms: int = 0
    last_price_change_ms: int = 0


def align_minute(ts_ms: int) -> int:
    return ts_ms - (ts_ms % CANDLE_MS)


class CandleEngine:
    """Feeds ticks in and yields completed candles per asset."""

    def __init__(self):
        self.assets: Dict[str, AssetState] = {}

    def state(self, symbol: str) -> AssetState:
        if symbol not in self.assets:
            self.assets[symbol] = AssetState(symbol=symbol)
        return self.assets[symbol]

    def add_tick(self, symbol: str, ts_ms: int, price: float) -> List[Candle]:
        """Add a tick, return the list of newly-closed candles (usually 0 or 1)."""
        st = self.state(symbol)
        local_ms = int(time.time() * 1000)
        st.last_frame_local_ms = local_ms

        # Dedup: identical ts+price
        if ts_ms == st.last_tick_ts and price == st.last_tick_price:
            return []
        if price != st.last_tick_price:
            st.last_price_change_ms = local_ms
        st.last_tick_ts = ts_ms
        st.last_tick_price = price
        st.tick_count += 1

        minute = align_minute(ts_ms)
        closed: List[Candle] = []

        if st.current is None:
            st.current = Candle(open_time=minute, open=price, high=price, low=price, close=price, ticks=1)
            return closed

        if minute > st.current.open_time:
            # Close any minute we skipped (mark gap-fills as unreliable)
            while st.current.open_time + CANDLE_MS < minute:
                st.candles.append(st.current)
                closed.append(st.current)
                gap_open = st.current.close
                st.current = Candle(
                    open_time=st.current.open_time + CANDLE_MS,
                    open=gap_open, high=gap_open, low=gap_open, close=gap_open,
                    ticks=0, ok=False,
                )
            # Now current minute is exactly one step before `minute`
            st.candles.append(st.current)
            closed.append(st.current)
            st.current = Candle(open_time=minute, open=price, high=price, low=price, close=price, ticks=1)
            return closed

        if minute < st.current.open_time:
            # Out-of-order: try to patch previous candle if it is the last closed
            if st.candles and st.candles[-1].open_time == minute:
                prev = st.candles[-1]
                prev.high = max(prev.high, price)
                prev.low = min(prev.low, price)
                prev.close = price
                prev.ticks += 1
            return closed

        # Same minute — extend current
        c = st.current
        c.high = max(c.high, price)
        c.low = min(c.low, price)
        c.close = price
        c.ticks += 1
        return closed

    def get_candles(self, symbol: str, count: int = 500, include_current: bool = True) -> List[Candle]:
        st = self.state(symbol)
        base = list(st.candles)[-count:]
        if include_current and st.current is not None:
            base = base + [st.current]
        return base

    def close_stale(self, now_ms: int) -> List[tuple]:
        """Forcibly close any current candle whose minute is already over."""
        results = []
        for sym, st in self.assets.items():
            if st.current is not None and now_ms >= st.current.open_time + CANDLE_MS:
                st.candles.append(st.current)
                results.append((sym, st.current))
                # Roll forward
                st.current = Candle(
                    open_time=align_minute(now_ms),
                    open=st.current.close, high=st.current.close,
                    low=st.current.close, close=st.current.close,
                    ticks=0, ok=False,
                )
        return results
