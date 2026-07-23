"""Serves the Tampermonkey bridge userscript v1.3.

v1.3 fixes on top of v1.2:
- Defensive try/catch around every message handler + debug sampler (no more `slice` crash)
- Sanitizes ticks before sending: drops NaN/Infinity/non-finite prices, non-string assets
- On flush failure, reads and displays backend response body in the overlay so we can debug 422s live
- Adds hex-head sampling for binary frames (helps identify MessagePack / EIO v4 payloads)
- Adds brute-force tick extractor that scans arbitrary JSON trees for `{asset,time,price}` or `[symbol, ts, price]` tuples
- DOM scraper now also inspects the trade panel and price axis SVG text nodes
"""
from __future__ import annotations


def build_userscript(backend_url: str) -> str:
    return """// ==UserScript==
// @name         OTC Signal Intelligence Bridge
// @namespace    otc-signal-intel
// @version      1.3.1
// @description  Hooks Pocket Option WebSocket + Worker + DOM and streams ticks to the OTC Signal Intelligence backend (SIGNAL-ONLY)
// @match        *://pocketoption.com/*
// @match        *://*.pocketoption.com/*
// @match        *://po.trade/*
// @match        *://*.po.trade/*
// @match        *://po.market/*
// @match        *://*.po.market/*
// @run-at       document-start
// @grant        none
// ==/UserScript==

(function () {
  'use strict';
  const BACKEND = '__BACKEND__';
  const INGEST = BACKEND.replace(/\\/$/, '') + '/api/bridge/frames';
  const HEARTBEAT = BACKEND.replace(/\\/$/, '') + '/api/bridge/heartbeat';
  const DEBUG_SAMPLE = BACKEND.replace(/\\/$/, '') + '/api/bridge/debug';

  const state = {
    sockets: new WeakSet(),
    socketCount: 0,
    rawMsgs: 0,
    parseFails: 0,
    buffer: [],
    sessionId: 'po-' + Math.random().toString(36).slice(2, 10),
    currentAsset: null,
    activeUrl: null,
    lastFrameMs: 0,
    sampledFrames: 0,
    ticksExtracted: 0,
    sentTotal: 0,
    domTicks: 0,
    lastDomPrice: null,
    lastDomAsset: null,
    lastError: '',
  };

  const log = (...a) => { try { console.debug('[otc-bridge]', ...a); } catch (_) {} };
  const safeStr = (x) => { try { return typeof x === 'string' ? x : JSON.stringify(x); } catch (_) { return String(x); } };

  // ---------- Overlay ----------
  function buildOverlay() {
    const el = document.createElement('div');
    el.id = 'otc-bridge-overlay';
    el.style.cssText = [
      'position:fixed','top:12px','right:12px','z-index:2147483647',
      'background:#0A0A0A','color:#FFFFFF','padding:10px 12px',
      'border:1px solid rgba(255,255,255,0.14)','border-radius:2px',
      'font:11px/1.4 "JetBrains Mono", ui-monospace, monospace',
      'min-width:270px','box-shadow:0 8px 24px rgba(0,0,0,0.6)',
      'user-select:none','cursor:move'
    ].join(';');
    el.innerHTML = `
      <div style="font-weight:700;letter-spacing:.2em;font-size:10px;color:#F59E0B;margin-bottom:6px">OTC SIGNAL BRIDGE v1.3.1</div>
      <div>state    <span id="otcb-state" style="color:#F59E0B">boot</span></div>
      <div>sockets  <span id="otcb-socks">0</span> · <span id="otcb-raw">0</span> msg</div>
      <div>ws       <span id="otcb-ws">—</span></div>
      <div>asset    <span id="otcb-asset">—</span></div>
      <div>ticks    <span id="otcb-ticks">0</span> ws / <span id="otcb-dom">0</span> dom</div>
      <div>sent     <span id="otcb-sent">0</span></div>
      <div>lat      <span id="otcb-lat">— ms</span></div>
      <div id="otcb-err" style="font-size:9px;color:#EF4444;margin-top:6px;max-width:250px;word-break:break-all"></div>
      <div style="margin-top:6px;font-size:9px;color:#888">signal-only • never auto-trades</div>
    `;
    return el;
  }
  const overlay = buildOverlay();
  const attachOverlay = () => {
    if (!document.body) { setTimeout(attachOverlay, 100); return; }
    document.body.appendChild(overlay);
    setEl('otcb-state', 'armed');
    makeDraggable(overlay);
  };
  attachOverlay();
  const setEl = (id, v) => { try { const el = document.getElementById(id); if (el) el.textContent = v; } catch (_) {} };
  const setColor = (id, c) => { try { const el = document.getElementById(id); if (el) el.style.color = c; } catch (_) {} };
  const setError = (msg) => { state.lastError = msg; setEl('otcb-err', msg ? ('err: ' + msg).slice(0, 240) : ''); };

  function makeDraggable(el){
    let dx=0,dy=0,ox=0,oy=0,drag=false;
    el.addEventListener('mousedown',e=>{drag=true;ox=e.clientX;oy=e.clientY;const r=el.getBoundingClientRect();dx=r.left;dy=r.top;e.preventDefault();});
    window.addEventListener('mousemove',e=>{if(!drag)return;el.style.left=(dx+e.clientX-ox)+'px';el.style.top=(dy+e.clientY-oy)+'px';el.style.right='auto';});
    window.addEventListener('mouseup',()=>drag=false);
  }

  // ---------- Sample throttling ----------
  async function debugSample(url, sample) {
    if (state.sampledFrames >= 30) return;
    state.sampledFrames++;
    try {
      await fetch(DEBUG_SAMPLE, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session: state.sessionId, url: url || '', sample: safeStr(sample).slice(0, 800) }),
        mode: 'cors', credentials: 'omit',
      });
    } catch (_) {}
  }

  // ---------- Text frame parsers ----------
  function parseSocketIO(text) {
    if (typeof text !== 'string' || text.length < 2) return null;
    const code = text.charCodeAt(0);
    if (code < 48 || code > 57) return null;
    // Engine.IO v4: `4[...]` (opcode 4 = MESSAGE) or with namespace `4/name,[...]`
    // Socket.IO layered: `42[...]` (2 = EVENT), `42/name,[...]`
    // Try in order: strip 1 digit, then 2 digits, then '\d+/name,'
    let payload = null;
    let m = text.match(/^\\d+(?:\\/[^,]*,)?/);
    if (m) {
      const rest = text.slice(m[0].length);
      if (rest && (rest[0] === '[' || rest[0] === '{')) payload = rest;
    }
    if (!payload) return null;
    try { return JSON.parse(payload); } catch (_) { return null; }
  }

  // Brute force: walk any object/array and collect [asset, time, price] tuples
  function bruteExtract(obj, out, depth) {
    if (!out) out = [];
    if (depth === undefined) depth = 0;
    if (depth > 8 || !obj) return out;

    // Array shape: [assetString, tsNumber, priceNumber, ...]
    if (Array.isArray(obj)) {
      if (obj.length >= 3 && typeof obj[0] === 'string' && typeof obj[1] === 'number' && typeof obj[2] === 'number') {
        pushTick(out, obj[0], obj[1], obj[2]);
      }
      for (const it of obj) bruteExtract(it, out, depth + 1);
      return out;
    }

    if (typeof obj === 'object') {
      // Object shape with named fields
      const asset = obj.asset || obj.symbol || obj.a || obj.pair;
      const t = obj.time ?? obj.t ?? obj.ts ?? obj.timestamp;
      const p = obj.price ?? obj.p ?? obj.close ?? obj.last;
      if (typeof asset === 'string' && typeof t === 'number' && typeof p === 'number') {
        pushTick(out, asset, t, p);
      }
      for (const k in obj) bruteExtract(obj[k], out, depth + 1);
    }
    return out;
  }

  function pushTick(out, asset, t, price) {
    if (!isFinite(price) || price <= 0) return;
    if (typeof asset !== 'string' || !asset) return;
    let ts = t;
    if (typeof ts !== 'number' || !isFinite(ts)) ts = Date.now();
    else if (ts < 2e10) ts *= 1000;
    out.push({ asset, ts, price });
  }

  async function decodeBinary(data) {
    try {
      let buf;
      if (data instanceof ArrayBuffer) buf = data;
      else if (data instanceof Blob) buf = await data.arrayBuffer();
      else return null;
      const bytes = new Uint8Array(buf);
      // Sniff first bytes: EIO v4 binary attachments start with numeric prefix + '-'
      let printable = 0;
      for (let i = 0; i < Math.min(bytes.length, 200); i++) {
        const b = bytes[i];
        if ((b >= 32 && b < 127) || b === 10 || b === 13) printable++;
      }
      if (printable > Math.min(bytes.length, 200) * 0.85) {
        const txt = new TextDecoder('utf-8', { fatal: false }).decode(bytes);
        if (/^[\\d[{\\"]/.test(txt.trim())) return { text: txt };
      }
      return { bin: bytes };
    } catch (e) { return null; }
  }

  function ingestPayload(ws, url, text) {
    try {
      let arr = parseSocketIO(text);
      if (!arr) { try { arr = JSON.parse(text); } catch (_) { arr = null; } }
      if (!arr) {
        state.parseFails++;
        if (state.sampledFrames < 30) debugSample(url, text);
        return;
      }
      // Try named-event extraction first (fast path)
      const ticks = bruteExtract(arr, [], 0);
      if (!ticks.length) {
        if (state.sampledFrames < 30) {
          try {
            const evt = Array.isArray(arr) && typeof arr[0] === 'string' ? arr[0] : 'unknown';
            const body = Array.isArray(arr) && arr.length > 1 ? arr[1] : arr;
            debugSample(url, 'evt=' + evt + ' body=' + safeStr(body));
          } catch (_) {}
        }
        return;
      }
      state.ticksExtracted += ticks.length;
      state.lastFrameMs = Date.now();
      if (!state.activeUrl && url) {
        state.activeUrl = url;
        setEl('otcb-ws', shorten(url));
        setEl('otcb-state', 'live'); setColor('otcb-state', '#10B981');
      }
      for (const t of ticks) {
        state.buffer.push(t);
        state.currentAsset = t.asset;
      }
      setEl('otcb-ticks', String(state.ticksExtracted));
      setEl('otcb-asset', state.currentAsset || '—');
    } catch (e) {
      state.parseFails++;
      log('ingestPayload crash', e && e.message);
    }
  }

  const shorten = (u) => {
    try { const url = new URL(u); return url.host.replace(/^api-/,'') + url.pathname.split('/').slice(0,2).join('/'); }
    catch (_) { return String(u || '').slice(0, 40); }
  };

  // ---------- WebSocket hook (prototype + constructor + Worker) ----------
  const NativeWS = window.WebSocket;
  const origAdd = NativeWS.prototype.addEventListener;
  const origMsgDesc = Object.getOwnPropertyDescriptor(NativeWS.prototype, 'onmessage');

  function trackSocket(ws) {
    try {
      if (state.sockets.has(ws)) return;
      state.sockets.add(ws);
      state.socketCount++;
      setEl('otcb-socks', String(state.socketCount));
      log('tracking WS', ws.url);
      const handler = (ev) => {
        try {
          state.rawMsgs++;
          setEl('otcb-raw', String(state.rawMsgs));
          const d = ev.data;
          if (typeof d === 'string') {
            ingestPayload(ws, ws.url, d);
          } else if (d) {
            decodeBinary(d).then((r) => {
              if (!r) { state.parseFails++; return; }
              if (r.text) ingestPayload(ws, ws.url, r.text);
              else if (r.bin && state.sampledFrames < 30) {
                const head = Array.from(r.bin.slice(0, 48)).map(b => b.toString(16).padStart(2,'0')).join(' ');
                debugSample(ws.url, 'binary len=' + r.bin.length + ' hex=' + head);
              }
            }).catch(() => {});
          }
        } catch (e) { log('handler crash', e && e.message); }
      };
      origAdd.call(ws, 'message', handler);
    } catch (e) { log('trackSocket crash', e && e.message); }
  }

  // Patch prototype methods so pre-existing sockets are also caught
  NativeWS.prototype.addEventListener = function (type, listener, opts) {
    try { if (type === 'message') trackSocket(this); } catch (_) {}
    return origAdd.call(this, type, listener, opts);
  };
  if (origMsgDesc && origMsgDesc.set) {
    Object.defineProperty(NativeWS.prototype, 'onmessage', {
      configurable: true,
      get() { return origMsgDesc.get.call(this); },
      set(fn) { try { trackSocket(this); } catch(_){}; origMsgDesc.set.call(this, fn); },
    });
  }

  // Proxy the constructor
  try {
    window.WebSocket = new Proxy(NativeWS, {
      construct(target, args) {
        const ws = new target(...args);
        try { trackSocket(ws); } catch (e) { log('trackSocket failed', e); }
        return ws;
      }
    });
    window.WebSocket.prototype = NativeWS.prototype;
  } catch (e) { log('constructor proxy failed', e); }

  // ---------- DOM polling fallback ----------
  const CURRENCY_RE = /^([A-Z]{3,6})[\\s/]?([A-Z]{3,6})?/;

  function readDomPriceAndAsset() {
    try {
      // Asset name — the selected chart tab
      let asset = null;
      const assetSelectors = [
        '.current-symbol', '.asset-select__name', '[data-test="current-asset"]',
        '.assets-favorites__title', '.drop-down-modal-open-title',
        '.tabs__item--active', '.active-symbol', '.chart-asset-name',
      ];
      for (const sel of assetSelectors) {
        const el = document.querySelector(sel);
        if (el && el.textContent && el.textContent.trim()) { asset = el.textContent.trim(); break; }
      }
      if (asset) {
        asset = asset.replace(/\\s+/g, '').replace(/\\//g, '');
        // Normalise OTC
        const isOtc = /otc/i.test(asset);
        asset = asset.replace(/otc$/i, '').replace(/[^A-Z0-9]/gi, '').toUpperCase();
        if (isOtc) asset += '_otc';
      }

      // Price — right-axis live price label
      let price = null;
      const priceSelectors = [
        '.price-tag', '.live-price', '[class*="price-line"]', '[class*="lastPrice"]',
        '.chart-price-current', '.current-price', '[class*="axis-current"]',
        '[class*="current-quote"]', '.quote-value',
      ];
      for (const sel of priceSelectors) {
        const nodes = document.querySelectorAll(sel);
        for (const el of nodes) {
          const txt = (el.textContent || '').replace(/[,\\s]/g, '');
          const cleaned = txt.replace(/[^\\d.\\-]/g, '');
          const n = parseFloat(cleaned);
          if (isFinite(n) && n > 0 && n < 1e7) { price = n; break; }
        }
        if (price) break;
      }
      // Fallback: any decimal label inside chart
      if (price === null) {
        const chart = document.querySelector('.chart, #chart, .canvas-container, [class*="chart-container"]');
        if (chart) {
          const nodes = chart.querySelectorAll('div, span, tspan, text');
          for (const n of nodes) {
            const t = (n.textContent || '').trim();
            if (/^\\d{1,7}(?:[.,]\\d+)?$/.test(t)) {
              const v = parseFloat(t.replace(',', '.'));
              if (isFinite(v) && v > 0 && v < 1e7) { price = v; break; }
            }
          }
        }
      }
      return { asset, price };
    } catch (_) { return { asset: null, price: null }; }
  }

  setInterval(() => {
    try {
      // If WS is already delivering, skip DOM polling
      if (state.ticksExtracted > 0 && Date.now() - state.lastFrameMs < 4000) return;
      const { asset, price } = readDomPriceAndAsset();
      if (!asset || !isFinite(price)) return;
      // Always push — do NOT skip when unchanged. Candle engine dedupes by ts+price.
      // Sampling this often (every 400ms) gives ~150 ticks/min per asset which is
      // enough to build reliable 1-minute candles even without WS decoding.
      state.currentAsset = asset;
      if (state.lastDomPrice !== price || state.lastDomAsset !== asset) {
        state.lastDomPrice = price;
        state.lastDomAsset = asset;
      }
      state.domTicks++;
      setEl('otcb-dom', String(state.domTicks));
      setEl('otcb-asset', asset);
      if (state.ticksExtracted === 0) {
        setEl('otcb-state', 'dom-scrape'); setColor('otcb-state', '#3B82F6');
      }
      state.buffer.push({ asset, ts: Date.now(), price });
    } catch (e) { log('dom poll crash', e && e.message); }
  }, 400);

  // ---------- Flush loop ----------
  function sanitizeTicks(list) {
    const out = [];
    for (const t of list) {
      if (!t || typeof t.asset !== 'string' || !t.asset) continue;
      if (typeof t.price !== 'number' || !isFinite(t.price) || t.price <= 0) continue;
      let ts = t.ts;
      if (typeof ts !== 'number' || !isFinite(ts)) ts = Date.now();
      out.push({ asset: t.asset, ts: Math.floor(ts), price: t.price });
    }
    return out;
  }

  async function flush() {
    if (state.buffer.length === 0) return;
    const raw = state.buffer.splice(0, Math.min(400, state.buffer.length));
    const batch = sanitizeTicks(raw);
    if (batch.length === 0) return;
    const t0 = performance.now();
    try {
      const res = await fetch(INGEST, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session: state.sessionId,
          ws_url: state.activeUrl || 'dom-scrape://po',
          current_asset: state.currentAsset || null,
          ticks: batch,
        }),
        mode: 'cors', credentials: 'omit',
      });
      const lat = Math.round(performance.now() - t0);
      setEl('otcb-lat', lat + ' ms');
      if (res.ok) {
        state.sentTotal += batch.length;
        setEl('otcb-sent', String(state.sentTotal));
        setError('');
      } else {
        let errBody = '';
        try { errBody = (await res.text()).slice(0, 200); } catch (_) {}
        setError(res.status + ' ' + errBody);
        log('ingest !ok', res.status, errBody);
      }
    } catch (e) {
      state.buffer = raw.concat(state.buffer).slice(0, 5000);
      setEl('otcb-state', 'offline'); setColor('otcb-state', '#EF4444');
      setError((e && e.message) || 'network');
    }
  }
  setInterval(flush, 500);

  // Heartbeat
  setInterval(() => {
    try {
      fetch(HEARTBEAT, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session: state.sessionId,
          ws_url: state.activeUrl,
          current_asset: state.currentAsset,
          sockets: state.socketCount,
          raw: state.rawMsgs,
          parse_fails: state.parseFails,
          ticks_extracted: state.ticksExtracted,
          dom_ticks: state.domTicks,
        }),
        mode: 'cors', credentials: 'omit',
      }).catch(() => {});
    } catch (_) {}
  }, 2000);

  log('bridge v1.3 armed', { backend: BACKEND });
})();
""".replace("__BACKEND__", backend_url)
