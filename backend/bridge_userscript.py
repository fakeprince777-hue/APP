"""Serves the Tampermonkey bridge userscript (v1.2).

Improvements over v1.1:
- Prototype-level WebSocket hook (catches sockets opened BEFORE the script)
- Also patches onmessage setter, addEventListener, and constructor via Proxy
- Worker constructor override — injects the same hook inside dedicated workers
- Fallback DOM price scraper (polls PocketOption's visible price/asset every 400ms)
- Diagnostics: shows sockets/raw/ticks/parse-fail counters in the overlay
- Sends debug samples of first unknown frame payloads so we can extend parsers
"""
from __future__ import annotations


def build_userscript(backend_url: str) -> str:
    return """// ==UserScript==
// @name         OTC Signal Intelligence Bridge
// @namespace    otc-signal-intel
// @version      1.2.0
// @description  Hooks Pocket Option's WebSocket + Worker + DOM to stream ticks to the OTC Signal Intelligence backend (SIGNAL-ONLY)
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
  };

  const log = (...a) => console.debug('[otc-bridge]', ...a);

  // ---------- Overlay ----------
  function buildOverlay() {
    const el = document.createElement('div');
    el.id = 'otc-bridge-overlay';
    el.style.cssText = [
      'position:fixed','top:12px','right:12px','z-index:2147483647',
      'background:#0A0A0A','color:#FFFFFF','padding:10px 12px',
      'border:1px solid rgba(255,255,255,0.14)','border-radius:2px',
      'font:11px/1.4 "JetBrains Mono", ui-monospace, monospace',
      'min-width:250px','box-shadow:0 8px 24px rgba(0,0,0,0.6)',
      'user-select:none','cursor:move'
    ].join(';');
    el.innerHTML = `
      <div style="font-weight:700;letter-spacing:.2em;font-size:10px;color:#F59E0B;margin-bottom:6px">OTC SIGNAL BRIDGE v1.2</div>
      <div>state    <span id="otcb-state" style="color:#F59E0B">boot</span></div>
      <div>sockets  <span id="otcb-socks">0</span> · <span id="otcb-raw">0</span> msg</div>
      <div>ws       <span id="otcb-ws">—</span></div>
      <div>asset    <span id="otcb-asset">—</span></div>
      <div>ticks    <span id="otcb-ticks">0</span> ws / <span id="otcb-dom">0</span> dom</div>
      <div>sent     <span id="otcb-sent">0</span></div>
      <div>lat      <span id="otcb-lat">— ms</span></div>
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
  const setEl = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
  const setColor = (id, c) => { const el = document.getElementById(id); if (el) el.style.color = c; };

  function makeDraggable(el){
    let dx=0,dy=0,ox=0,oy=0,drag=false;
    el.addEventListener('mousedown',e=>{drag=true;ox=e.clientX;oy=e.clientY;const r=el.getBoundingClientRect();dx=r.left;dy=r.top;e.preventDefault();});
    window.addEventListener('mousemove',e=>{if(!drag)return;el.style.left=(dx+e.clientX-ox)+'px';el.style.top=(dy+e.clientY-oy)+'px';el.style.right='auto';});
    window.addEventListener('mouseup',()=>drag=false);
  }

  // ---------- Frame parsers ----------
  function parseSocketIO(text) {
    if (typeof text !== 'string' || text.length < 3) return null;
    const code = text.charCodeAt(0);
    if (code < 48 || code > 57) return null;
    const m = text.match(/^\\d+(?:\\/[^,]+,)?/);
    if (!m) return null;
    const payload = text.slice(m[0].length);
    if (!payload || payload[0] !== '[') return null;
    try { return JSON.parse(payload); } catch (_) { return null; }
  }

  function extractTicks(arr) {
    if (!Array.isArray(arr) || arr.length < 2) return [];
    const [name, body] = arr;
    if (typeof name !== 'string') return [];
    const ticks = [];
    const push = (asset, t, p) => {
      if (typeof p !== 'number' || !isFinite(p)) return;
      if (typeof asset !== 'string' || !asset) return;
      let ts = t;
      if (typeof ts === 'number' && ts < 2e10) ts *= 1000;
      if (typeof ts !== 'number') ts = Date.now();
      ticks.push({ asset, ts, price: p });
    };
    if (Array.isArray(body)) {
      for (const row of body) {
        if (Array.isArray(row)) {
          if (row.length >= 3) push(String(row[0]), row[1], Number(row[2]));
        } else if (row && typeof row === 'object') {
          push(row.asset || row.a || row.symbol, row.time || row.t || row.ts, Number(row.price ?? row.p));
        }
      }
    } else if (body && typeof body === 'object') {
      push(body.asset || body.a || body.symbol, body.time || body.t || body.ts, Number(body.price ?? body.p));
    }
    if (ticks.length === 0 && arr.length >= 4 && typeof arr[1] === 'string') {
      push(arr[1], arr[2], Number(arr[3]));
    }
    return ticks;
  }

  async function decodeBinary(data) {
    try {
      let buf;
      if (data instanceof ArrayBuffer) buf = data;
      else if (data instanceof Blob) buf = await data.arrayBuffer();
      else return null;
      const bytes = new Uint8Array(buf);
      // Text-ish binary?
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

  async function debugSample(url, sample) {
    if (state.sampledFrames >= 20) return; // cap
    state.sampledFrames++;
    try {
      await fetch(DEBUG_SAMPLE, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ session: state.sessionId, url, sample }),
        mode: 'cors', credentials: 'omit',
      });
    } catch (_) {}
  }

  function ingestPayload(ws, url, text) {
    let arr = parseSocketIO(text);
    if (!arr) { try { arr = JSON.parse(text); } catch (_) { arr = null; } }
    if (!arr) {
      state.parseFails++;
      if (state.sampledFrames < 20) debugSample(url, text.slice(0, 400));
      return;
    }
    const ticks = extractTicks(arr);
    if (!ticks.length) {
      // Log the event name so we can extend parser
      if (state.sampledFrames < 20 && Array.isArray(arr) && typeof arr[0] === 'string') {
        debugSample(url, 'evt=' + arr[0] + ' body=' + JSON.stringify(arr[1]).slice(0, 200));
      }
      return;
    }
    state.ticksExtracted += ticks.length;
    state.lastFrameMs = Date.now();
    if (!state.activeUrl) {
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
  }

  const shorten = (u) => {
    try { const url = new URL(u); return url.host.replace(/^api-/,'') + url.pathname.split('/').slice(0,2).join('/'); }
    catch (_) { return String(u).slice(0, 40); }
  };

  // ---------- WebSocket hook (prototype + constructor + Worker) ----------
  const NativeWS = window.WebSocket;
  const origAdd = NativeWS.prototype.addEventListener;
  const origMsgDesc = Object.getOwnPropertyDescriptor(NativeWS.prototype, 'onmessage');

  function trackSocket(ws) {
    if (state.sockets.has(ws)) return;
    state.sockets.add(ws);
    state.socketCount++;
    setEl('otcb-socks', String(state.socketCount));
    log('tracking WS', ws.url);
    const handler = (ev) => {
      state.rawMsgs++;
      setEl('otcb-raw', String(state.rawMsgs));
      const d = ev.data;
      if (typeof d === 'string') {
        ingestPayload(ws, ws.url, d);
      } else if (d) {
        decodeBinary(d).then((r) => {
          if (!r) { state.parseFails++; return; }
          if (r.text) ingestPayload(ws, ws.url, r.text);
          else if (r.bin && state.sampledFrames < 20) {
            debugSample(ws.url, 'binary len=' + r.bin.length + ' head=' + Array.from(r.bin.slice(0, 32)).join(','));
          }
        });
      }
    };
    origAdd.call(ws, 'message', handler);
    origAdd.call(ws, 'close', () => log('WS closed', ws.url));
    origAdd.call(ws, 'error', () => log('WS error', ws.url));
  }

  // Patch prototype methods so pre-existing sockets are also caught
  NativeWS.prototype.addEventListener = function (type, listener, opts) {
    if (type === 'message') trackSocket(this);
    return origAdd.call(this, type, listener, opts);
  };
  if (origMsgDesc && origMsgDesc.set) {
    Object.defineProperty(NativeWS.prototype, 'onmessage', {
      configurable: true,
      get() { return origMsgDesc.get.call(this); },
      set(fn) { trackSocket(this); origMsgDesc.set.call(this, fn); },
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

  // Worker override: rewrite worker source to inject the same hook inside the worker
  try {
    const NativeWorker = window.Worker;
    const hookSrc = `
      (function(){
        const NW = self.WebSocket;
        const oa = NW.prototype.addEventListener;
        function track(ws){
          try{
            oa.call(ws, 'message', ev => {
              try { self.postMessage({__otc_bridge__:true, url: ws.url, data: typeof ev.data === 'string' ? ev.data : null}); } catch(_){}
            });
          }catch(_){}
        }
        NW.prototype.addEventListener = function(t,l,o){ if(t==='message') track(this); return oa.call(this,t,l,o); };
        self.WebSocket = new Proxy(NW, { construct(t,a){ const w = new t(...a); track(w); return w; } });
      })();
    `;
    window.Worker = function (url, opts) {
      try {
        // If url is a Blob URL or same-origin script, we prepend our hook via a wrapper blob
        const wrapperSrc = hookSrc + '\\nimportScripts(' + JSON.stringify(String(url)) + ');';
        const blob = new Blob([wrapperSrc], { type: 'application/javascript' });
        const wrapped = URL.createObjectURL(blob);
        const w = new NativeWorker(wrapped, opts);
        const origPost = w.onmessage;
        w.addEventListener('message', (ev) => {
          if (ev.data && ev.data.__otc_bridge__) {
            state.rawMsgs++;
            setEl('otcb-raw', String(state.rawMsgs));
            if (typeof ev.data.data === 'string') ingestPayload(null, ev.data.url || 'worker', ev.data.data);
          }
        });
        return w;
      } catch (e) {
        log('worker wrap failed', e);
        return new NativeWorker(url, opts);
      }
    };
    window.Worker.prototype = NativeWorker.prototype;
  } catch (e) { log('worker hook failed', e); }

  // ---------- DOM polling fallback ----------
  // Pocket Option shows the live price on the right price axis. We try several selectors
  // and fall back to scanning any element whose text is a decimal number near the chart.
  function readDomPriceAndAsset() {
    try {
      // Asset name — the selected chart tab
      let asset = null;
      const assetSel = document.querySelector('.current-symbol, .asset-select__name, [data-test="current-asset"], .assets-favorites__title, .drop-down-modal-open-title');
      if (assetSel && assetSel.textContent) asset = assetSel.textContent.trim();
      if (!asset) {
        const tab = document.querySelector('.tab--asset-active, .tabs__item--active, .active .assets-block__name');
        if (tab && tab.textContent) asset = tab.textContent.trim();
      }
      if (asset) {
        asset = asset.replace(/\\s+/g, '').replace('/', '');
        if (!/otc/i.test(asset)) asset += '_otc';
        else asset = asset.replace(/otc$/i, '_otc');
      }

      // Price — right-axis live price label
      let price = null;
      const priceCandidates = document.querySelectorAll(
        '.price-tag, .live-price, [class*="price-line"], [class*="lastPrice"], ' +
        '.chart-price-current, .current-price, [class*="axis-current"]'
      );
      for (const el of priceCandidates) {
        const txt = (el.textContent || '').replace(/[,\\s]/g, '').replace(/[^\\d.\\-]/g, '');
        const n = parseFloat(txt);
        if (isFinite(n) && n > 0) { price = n; break; }
      }
      // Fallback: scan for a numeric label inside the chart area
      if (price === null) {
        const chart = document.querySelector('.chart, #chart, .canvas-container, [class*="chart-container"]');
        if (chart) {
          const nodes = chart.querySelectorAll('div, span, tspan');
          for (const n of nodes) {
            const t = (n.textContent || '').trim();
            if (/^\\d{1,7}(?:[.,]\\d+)?$/.test(t)) {
              const v = parseFloat(t.replace(',', '.'));
              if (v > 0 && v < 1e7) { price = v; break; }
            }
          }
        }
      }
      return { asset, price };
    } catch (_) { return { asset: null, price: null }; }
  }

  setInterval(() => {
    // If WS is already delivering, skip DOM polling
    if (state.ticksExtracted > 0 && Date.now() - state.lastFrameMs < 4000) return;
    const { asset, price } = readDomPriceAndAsset();
    if (!asset || !isFinite(price)) return;
    if (state.lastDomPrice === price && state.lastDomAsset === asset) return;
    state.lastDomPrice = price;
    state.lastDomAsset = asset;
    state.currentAsset = asset;
    state.domTicks++;
    setEl('otcb-dom', String(state.domTicks));
    setEl('otcb-asset', asset);
    setEl('otcb-state', 'dom-scrape'); setColor('otcb-state', '#3B82F6');
    state.buffer.push({ asset, ts: Date.now(), price });
  }, 400);

  // ---------- Flush loop ----------
  async function flush() {
    if (state.buffer.length === 0) return;
    const batch = state.buffer.splice(0, Math.min(400, state.buffer.length));
    const t0 = performance.now();
    try {
      const res = await fetch(INGEST, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          session: state.sessionId,
          ws_url: state.activeUrl || 'dom-scrape://po',
          current_asset: state.currentAsset,
          ticks: batch,
        }),
        mode: 'cors', credentials: 'omit',
      });
      const lat = Math.round(performance.now() - t0);
      setEl('otcb-lat', lat + ' ms');
      if (res.ok) {
        state.sentTotal += batch.length;
        setEl('otcb-sent', String(state.sentTotal));
      } else {
        log('ingest !ok', res.status);
      }
    } catch (e) {
      state.buffer = batch.concat(state.buffer).slice(0, 5000);
      setEl('otcb-state', 'offline'); setColor('otcb-state', '#EF4444');
    }
  }
  setInterval(flush, 500);

  // Heartbeat
  setInterval(() => {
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
  }, 2000);

  log('bridge v1.2 armed', { backend: BACKEND });
})();
""".replace("__BACKEND__", backend_url)
