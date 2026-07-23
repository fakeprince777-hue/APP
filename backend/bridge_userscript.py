"""Serves the Tampermonkey / Violentmonkey userscript that the operator
installs in their own browser. The script hooks window.WebSocket on
pocketoption.com BEFORE any page script runs, detects the market feed by
message frequency + payload shape, and forwards parsed ticks to our
backend `/api/bridge/frames` endpoint.
"""
from __future__ import annotations


def build_userscript(backend_url: str) -> str:
    return f"""// ==UserScript==
// @name         OTC Signal Intelligence Bridge
// @namespace    otc-signal-intel
// @version      1.1.0
// @description  Hooks Pocket Option's WebSocket and streams ticks to the OTC Signal Intelligence backend (SIGNAL-ONLY, never places trades)
// @match        *://pocketoption.com/*
// @match        *://*.pocketoption.com/*
// @match        *://po.trade/*
// @match        *://*.po.trade/*
// @match        *://po.market/*
// @match        *://*.po.market/*
// @run-at       document-start
// @grant        none
// ==/UserScript==

(function () {{
  'use strict';
  const BACKEND = '{backend_url}';
  const INGEST = BACKEND.replace(/\\/$/, '') + '/api/bridge/frames';
  const HEARTBEAT = BACKEND.replace(/\\/$/, '') + '/api/bridge/heartbeat';

  const state = {{
    sockets: new Map(),   // ws -> {{url, msgs, lastMsg, firstMsg, isFeed}}
    activeFeed: null,
    activeUrl: null,
    buffer: [],
    lastFlush: 0,
    sessionId: 'po-' + Math.random().toString(36).slice(2, 10),
    currentAsset: null,
  }};

  const log = (...a) => console.debug('[otc-bridge]', ...a);

  // ---------- Overlay ----------
  const overlay = document.createElement('div');
  overlay.id = 'otc-bridge-overlay';
  overlay.style.cssText = [
    'position:fixed','top:12px','right:12px','z-index:999999',
    'background:#0A0A0A','color:#FFFFFF','padding:10px 12px',
    'border:1px solid rgba(255,255,255,0.12)','border-radius:2px',
    'font:11px/1.4 "JetBrains Mono", ui-monospace, monospace',
    'min-width:230px','box-shadow:0 8px 24px rgba(0,0,0,0.6)'
  ].join(';');
  overlay.innerHTML = `
    <div style="font-weight:700;letter-spacing:.2em;font-size:10px;color:#F59E0B;margin-bottom:6px">OTC SIGNAL BRIDGE</div>
    <div>state <span id="otcb-state" style="color:#F59E0B">boot</span></div>
    <div>ws    <span id="otcb-ws">—</span></div>
    <div>asset <span id="otcb-asset">—</span></div>
    <div>ticks <span id="otcb-ticks">0</span> / <span id="otcb-sent">0</span></div>
    <div>lat   <span id="otcb-lat">— ms</span></div>
    <div style="margin-top:6px;font-size:9px;color:#888">signal-only • never auto-trades</div>
  `;
  const attachOverlay = () => {{
    if (!document.body) {{ setTimeout(attachOverlay, 100); return; }}
    document.body.appendChild(overlay);
    document.getElementById('otcb-state').textContent = 'ready';
  }};
  attachOverlay();
  const setEl = (id, v) => {{ const el = document.getElementById(id); if (el) el.textContent = v; }};

  // ---------- Frame parsers ----------
  // Pocket Option uses socket.io + engine.io. The market-data frames arrive as
  // text messages beginning with digits (engine.io opcodes) or as binary.
  //
  // Known event names encountered in the feed: "updateStream", "loadHistoryPeriod",
  // "successupdateBalance", etc. We only care about tick-like arrays.

  function parseSocketIO(text) {{
    // engine.io text: "42/name,[event, payload]"  or  "42[event, payload]"
    if (typeof text !== 'string') return null;
    if (text.length < 3) return null;
    const code = text.charCodeAt(0);
    if (code < 48 || code > 57) return null;
    // strip engine.io/socket.io prefix
    const m = text.match(/^\\d+(?:\\/[^,]+,)?/);
    if (!m) return null;
    const payload = text.slice(m[0].length);
    if (!payload || payload[0] !== '[') return null;
    try {{
      return JSON.parse(payload);
    }} catch (_) {{ return null; }}
  }}

  function extractTicks(arr) {{
    // Common Pocket Option shape observed:
    //   ["updateStream", [ [assetId|assetName, unixSeconds, price], ... ]]
    // Alternative:
    //   ["updateStream", {{"asset":"EURUSD_otc","time":..,"price":..}}]
    if (!Array.isArray(arr) || arr.length < 2) return [];
    const [name, body] = arr;
    if (typeof name !== 'string') return [];
    const ticks = [];
    const pushEntry = (asset, t, p) => {{
      if (typeof p !== 'number' || !isFinite(p)) return;
      let ts = t;
      if (typeof ts === 'number' && ts < 2e10) ts *= 1000; // seconds -> ms
      if (typeof ts !== 'number') ts = Date.now();
      if (typeof asset !== 'string' || !asset) return;
      ticks.push({{ asset, ts, price: p }});
    }};
    if (Array.isArray(body)) {{
      // Could be array of arrays or array-of-objects
      for (const row of body) {{
        if (Array.isArray(row)) {{
          if (row.length >= 3) pushEntry(String(row[0]), row[1], Number(row[2]));
        }} else if (row && typeof row === 'object') {{
          pushEntry(row.asset || row.a || row.symbol, row.time || row.t || row.ts, Number(row.price ?? row.p));
        }}
      }}
    }} else if (body && typeof body === 'object') {{
      pushEntry(body.asset || body.a || body.symbol, body.time || body.t || body.ts, Number(body.price ?? body.p));
    }}
    // Direct 3-tuple form: ["updateStream", "EURUSD_otc", ts, price]
    if (ticks.length === 0 && arr.length >= 4 && typeof arr[1] === 'string') {{
      pushEntry(arr[1], arr[2], Number(arr[3]));
    }}
    return ticks;
  }}

  async function decodeBinary(data) {{
    try {{
      let buf;
      if (data instanceof ArrayBuffer) buf = data;
      else if (data instanceof Blob) buf = await data.arrayBuffer();
      else return null;
      const bytes = new Uint8Array(buf);
      // Attempt UTF-8 decode; PO occasionally masks text frames as binary
      const txt = new TextDecoder('utf-8', {{ fatal: false }}).decode(bytes);
      if (txt && txt.length && /^[\\d[\\{{"]/.test(txt.trim())) return txt;
    }} catch (e) {{}}
    return null;
  }}

  function ingestPayload(sockInfo, text) {{
    // Try socket.io first, then plain JSON
    let arr = parseSocketIO(text);
    if (!arr) {{
      try {{ arr = JSON.parse(text); }} catch (_) {{ arr = null; }}
    }}
    if (!arr) return;
    const ticks = extractTicks(arr);
    if (!ticks.length) return;
    sockInfo.isFeed = true;
    if (!state.activeFeed) {{
      state.activeFeed = sockInfo.ws;
      state.activeUrl = sockInfo.url;
      setEl('otcb-ws', shorten(sockInfo.url));
      setEl('otcb-state', 'live');
      document.getElementById('otcb-state').style.color = '#10B981';
    }}
    for (const t of ticks) {{
      state.buffer.push(t);
      state.currentAsset = t.asset;
    }}
    setEl('otcb-ticks', String(state.buffer.length + sentTotal));
    setEl('otcb-asset', state.currentAsset || '—');
  }}

  const shorten = (u) => {{
    try {{ const url = new URL(u); return url.host.replace(/^api-/,'') + url.pathname.split('/').slice(0,2).join('/'); }}
    catch (_) {{ return String(u).slice(0, 40); }}
  }};

  // ---------- WebSocket hook (must run at document-start) ----------
  const NativeWS = window.WebSocket;
  function HookedWS(url, protocols) {{
    const ws = protocols !== undefined ? new NativeWS(url, protocols) : new NativeWS(url);
    const info = {{ ws, url: String(url), msgs: 0, firstMsg: 0, lastMsg: 0, isFeed: false }};
    state.sockets.set(ws, info);
    log('WS opened', url);

    const origAdd = ws.addEventListener.bind(ws);
    const handleFrame = (ev) => {{
      info.msgs++;
      info.lastMsg = Date.now();
      if (!info.firstMsg) info.firstMsg = info.lastMsg;
      const d = ev.data;
      if (typeof d === 'string') {{
        ingestPayload(info, d);
      }} else if (d) {{
        decodeBinary(d).then((t) => t && ingestPayload(info, t));
      }}
    }};

    ws.addEventListener('message', handleFrame);
    ws.addEventListener('close', () => {{
      state.sockets.delete(ws);
      if (state.activeFeed === ws) {{
        state.activeFeed = null;
        state.activeUrl = null;
        setEl('otcb-state', 'reconnect');
        document.getElementById('otcb-state').style.color = '#F59E0B';
      }}
    }});
    return ws;
  }}
  HookedWS.prototype = NativeWS.prototype;
  HookedWS.CONNECTING = NativeWS.CONNECTING;
  HookedWS.OPEN = NativeWS.OPEN;
  HookedWS.CLOSING = NativeWS.CLOSING;
  HookedWS.CLOSED = NativeWS.CLOSED;
  try {{ Object.defineProperty(window, 'WebSocket', {{ value: HookedWS, writable: false, configurable: false }}); }}
  catch (e) {{ window.WebSocket = HookedWS; }}

  // ---------- Flush loop ----------
  let sentTotal = 0;
  let lastAck = 0;
  async function flush() {{
    if (state.buffer.length === 0) return;
    const batch = state.buffer.splice(0, Math.min(400, state.buffer.length));
    const t0 = performance.now();
    try {{
      const res = await fetch(INGEST, {{
        method: 'POST',
        headers: {{ 'Content-Type': 'application/json' }},
        body: JSON.stringify({{
          session: state.sessionId,
          ws_url: state.activeUrl,
          current_asset: state.currentAsset,
          ticks: batch,
        }}),
        mode: 'cors',
        credentials: 'omit',
      }});
      lastAck = Date.now();
      const lat = Math.round(performance.now() - t0);
      setEl('otcb-lat', lat + ' ms');
      sentTotal += batch.length;
      setEl('otcb-sent', String(sentTotal));
      if (!res.ok) log('ingest !ok', res.status);
    }} catch (e) {{
      // Put frames back to retry
      state.buffer = batch.concat(state.buffer).slice(0, 5000);
      setEl('otcb-state', 'offline');
    }}
  }}
  setInterval(flush, 500);

  // Heartbeat + feed watchdog
  setInterval(() => {{
    const now = Date.now();
    let anyLive = false;
    for (const info of state.sockets.values()) {{
      if (info.lastMsg && now - info.lastMsg < 5000) anyLive = true;
    }}
    if (!anyLive && state.activeFeed) {{
      setEl('otcb-state', 'stalled');
      document.getElementById('otcb-state').style.color = '#EF4444';
    }} else if (state.activeFeed) {{
      setEl('otcb-state', 'live');
      document.getElementById('otcb-state').style.color = '#10B981';
    }}
    fetch(HEARTBEAT, {{
      method: 'POST',
      headers: {{'Content-Type':'application/json'}},
      body: JSON.stringify({{ session: state.sessionId, ws_url: state.activeUrl, current_asset: state.currentAsset, sockets: state.sockets.size }}),
      mode:'cors', credentials:'omit'
    }}).catch(()=>{{}});
  }}, 2000);

  log('bridge armed');
}})();
"""
