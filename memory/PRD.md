# OTC Signal Intelligence Platform — PRD

## Original request
Institutional-grade Pocket Option OTC signal intelligence platform. Auto-connect to Pocket Option WebSocket, signal-only, all OTC markets. Advanced indicators, market regime engine, 4-layer signal validation, 0-100 confidence scoring, professional operator dashboard.

## Platform constraint
Emergent hosts web apps (React + FastAPI + Mongo) — Electron/Puppeteer .exe and server-side browser control are not possible here. Auto-detection of Pocket Option's WebSocket is delivered via a Tampermonkey **userscript** the operator installs in their own browser. The userscript hooks `window.WebSocket` at `document-start`, identifies the market feed by frequency + payload shape, auto-handles reconnects & region switches (api-msk/eu/us/spb), and streams parsed ticks to our `POST /api/bridge/frames`.

## Architecture
- Backend `/app/backend`:
  - `assets.py` — 129 Pocket Option OTC symbols (forex/crypto/commodity/stock/index)
  - `candles.py` — CandleEngine: dedupe, out-of-order, 1m OHLCV, gap detection, rolling 2000-cache
  - `indicators.py` — EMA/HMA/Supertrend/RSI-Wilder/StochRSI/MACD/Momentum/ATR/Bollinger/Keltner/swings/ADX
  - `signals.py` — regime classifier (6 states), 4-layer validation, confidence (0-100), tier PREMIUM/HIGH/MEDIUM/REJECT, anti-noise filters
  - `simulator.py` — synthetic OTC-like walker for demo when bridge not connected (warms up 120 candles instantly)
  - `bridge_userscript.py` — dynamically served Tampermonkey userscript
  - `server.py` — FastAPI routes + WebSocket hub for dashboard clients
- Frontend `/app/frontend`:
  - `pages/Dashboard.jsx` — tactical dark terminal, live candle chart, EMAs, signal card, indicator readouts, signal history, live WS state
  - `pages/BridgeInstall.jsx` — 3-step onboarding + copy-able userscript
  - Components: SignalCard, CandleChart, AssetSelector (Shadcn Command), IndicatorsPanel, SignalHistory, StatusBar

## Implemented (2026-07-23)
- 129 OTC assets catalog (forex, crypto, commodity, stock, index)
- Full indicator engine implemented from scratch
- Regime engine (Trend Bull/Bear, Range Low/High, Expansion, Compression)
- 4-layer signal validation, confidence 0-100, reject <72, tiers PREMIUM/HIGH/MEDIUM
- Anti-noise filters (wick, RSI shock, ATR spike, duplicate)
- Live tick ingest via `/api/bridge/frames`, heartbeat, WS broadcast
- Tampermonkey userscript auto-hooks Pocket Option WS (all regions)
- Simulator mode with 120-minute warmup for instant demo signals
- Dashboard live via WebSocket, candle countdown, data quality gauge
- CSV export, MongoDB persistence (candles_1m, signals, raw_frames)

## Signal output format
Direction UP/DOWN/WAIT, confidence 0-100, tier, entry_time (next candle open), expiry_time (+1m), entry_price, regime, reason summary, signal_id (asset-close_ts-dir-hash), data_quality 0-100, indicators dict.

## Backlog / next
- P1: Backtest engine + HTML performance reports
- P1: Per-regime win-rate calibration table
- P1: Draggable overlay injected on Pocket Option page (currently only status pill)
- P2: Redis cache
- P2: Better socket.io v4 binary msgpack decoder for Pocket Option
- P2: Multi-timeframe (3m/5m) confluence
