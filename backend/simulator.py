"""Synthetic price walker used ONLY when no live bridge is connected.

Generates a plausible OTC-like tick stream so operators can see the pipeline
working before installing the userscript bridge. The dashboard clearly labels
whether the current feed is `BRIDGE` (real) or `SIMULATED`.
"""
from __future__ import annotations

import asyncio
import math
import random
import time
from typing import Dict, Optional


class TickSimulator:
    """Runs one asset with a mean-reverting random walk + volatility regimes."""

    def __init__(self, assets: list[str], on_tick):
        self.assets = assets
        self.on_tick = on_tick  # async callable(symbol, ts_ms, price)
        self._task: Optional[asyncio.Task] = None
        self._prices: Dict[str, float] = {}
        self._running = False
        # Seed prices per category
        for a in assets:
            if a.startswith("XAU"):
                self._prices[a] = 2400.0
            elif a.startswith("XAG"):
                self._prices[a] = 30.0
            elif a.startswith("BTC"):
                self._prices[a] = 68000.0
            elif a.startswith("ETH"):
                self._prices[a] = 3500.0
            elif a.startswith("#"):
                self._prices[a] = 180.0
            elif "JPY" in a:
                self._prices[a] = 150.0 + random.random()
            else:
                self._prices[a] = 1.0 + random.random() * 0.5

    def start(self):
        if self._running:
            return
        self._running = True
        self._task = asyncio.create_task(self._run())

    async def warmup(self, minutes: int = 120):
        """Seed the pipeline with `minutes` of synthetic 1m candles instantly."""
        now = int(time.time() * 1000)
        aligned = now - (now % 60_000)
        for offset in range(minutes, 0, -1):
            base_ts = aligned - offset * 60_000
            for a in self.assets:
                price = self._prices[a]
                # Simulate a series of ticks across the minute
                for step in range(0, 60, 6):
                    ts = base_ts + step * 1000
                    scale = price * 0.00015
                    price = max(0.00001, price + (random.random() - 0.5) * scale * 2)
                    self._prices[a] = price
                    await self.on_tick(a, ts, round(price, 6))

    def stop(self):
        self._running = False
        if self._task:
            self._task.cancel()
            self._task = None

    async def _run(self):
        try:
            while self._running:
                now = int(time.time() * 1000)
                for a in self.assets:
                    price = self._prices[a]
                    scale = price * 0.00015
                    trend = math.sin(now / 30000 + hash(a) % 100) * scale * 0.3
                    noise = (random.random() - 0.5) * scale * 2
                    price = max(0.00001, price + trend + noise)
                    self._prices[a] = price
                    await self.on_tick(a, now, round(price, 6))
                await asyncio.sleep(0.5)  # 2 Hz per asset
        except asyncio.CancelledError:
            pass
