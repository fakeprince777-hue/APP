import { useEffect, useMemo, useRef, useState } from "react";
import AssetSelector from "../components/AssetSelector";
import BridgeIndicator from "../components/BridgeIndicator";
import CandleChart from "../components/CandleChart";
import Scanner from "../components/Scanner";
import SignalCard from "../components/SignalCard";
import IndicatorsPanel from "../components/IndicatorsPanel";
import SignalHistory from "../components/SignalHistory";
import StatusBar from "../components/StatusBar";
import { toast } from "sonner";
import {
  fetchAssets, fetchCandles, fetchSignals, fetchState,
  openDashboardWs, startSimulator, stopSimulator, csvUrl,
} from "../lib/api";

const CANDLE_MS = 60000;

export default function Dashboard() {
  const [assets, setAssets] = useState([]);
  const [asset, setAsset] = useState("EURUSD_otc");
  const [candles, setCandles] = useState([]);
  const [signals, setSignals] = useState([]);
  const [currentSignal, setCurrentSignal] = useState(null);
  const [scannerRows, setScannerRows] = useState([]);
  const [state, setState] = useState(null);
  const [tickCount, setTickCount] = useState(0);
  const [candleCountdown, setCandleCountdown] = useState("00:00");
  const wsRef = useRef(null);
  const assetRef = useRef(asset);

  useEffect(() => { assetRef.current = asset; }, [asset]);

  // Load static asset catalog once
  useEffect(() => {
    fetchAssets().then((a) => {
      setAssets(a);
      if (a.length && !a.find((x) => x.symbol === asset)) setAsset(a[0].symbol);
    }).catch(() => toast.error("Failed to load asset catalog"));
    fetchState().then(setState).catch(() => {});
    fetchSignals(null, 25).then(setSignals).catch(() => {});
    fetch(`${process.env.REACT_APP_BACKEND_URL}/api/scanner`).then(r => r.json()).then(d => setScannerRows(d.rows || [])).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  // Load candles + signals when asset changes
  useEffect(() => {
    if (!asset) return;
    fetchCandles(asset, 200).then((d) => {
      const arr = [...(d.candles || [])];
      if (d.current) arr.push(d.current);
      setCandles(arr);
    }).catch(() => {});
    fetchSignals(asset, 1).then((s) => setCurrentSignal(s[0] || null)).catch(() => {});
  }, [asset]);

  // Open dashboard WebSocket
  useEffect(() => {
    let closed = false;
    const connect = () => {
      const ws = openDashboardWs((msg) => {
        if (msg.type === "state" || msg.type === "hello") {
          setState((prev) => ({ ...(prev || {}), bridge: msg.state }));
        } else if (msg.type === "tick") {
          if (msg.asset === assetRef.current) {
            setTickCount((n) => n + 1);
            setCandles((prev) => {
              if (!prev.length) return [msg.candle];
              const last = prev[prev.length - 1];
              if (last && last.open_time === msg.candle.open_time) {
                return [...prev.slice(0, -1), msg.candle];
              }
              return [...prev, msg.candle].slice(-500);
            });
          }
        } else if (msg.type === "candle_close") {
          if (msg.asset === assetRef.current) {
            setCandles((prev) => {
              const last = prev[prev.length - 1];
              if (last && last.open_time === msg.candle.open_time) {
                return [...prev.slice(0, -1), msg.candle];
              }
              return [...prev, msg.candle].slice(-500);
            });
          }
        } else if (msg.type === "scanner") {
          setScannerRows(msg.scanner?.rows || []);
        } else if (msg.type === "signal") {
          const s = msg.signal;
          setSignals((prev) => [s, ...prev].slice(0, 50));
          if (s.asset === assetRef.current) {
            setCurrentSignal(s);
            if (s.direction !== "WAIT") {
              toast(`${s.direction} ${s.asset}`, {
                description: `${s.tier} • ${s.confidence}% • ${s.reason}`,
                duration: 6000,
              });
            }
          }
        }
      }, () => {}, () => {
        if (!closed) setTimeout(connect, 1500);
      });
      wsRef.current = ws;
    };
    connect();
    return () => {
      closed = true;
      if (wsRef.current) try { wsRef.current.close(); } catch (_) {}
    };
  }, []);

  // Candle countdown
  useEffect(() => {
    const tick = () => {
      const now = Date.now();
      const next = now + (CANDLE_MS - (now % CANDLE_MS));
      const remain = Math.max(0, next - now);
      const s = Math.floor(remain / 1000);
      setCandleCountdown(`${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`);
    };
    tick();
    const id = setInterval(tick, 250);
    return () => clearInterval(id);
  }, []);

  const lastCandle = candles[candles.length - 1];

  const feedAge = state?.bridge?.last_frame_age_ms;
  const dataQuality = useMemo(() => {
    if (feedAge === undefined || feedAge === null || feedAge < 0) return 0;
    if (feedAge < 2000) return 100;
    if (feedAge < 5000) return 80;
    if (feedAge < 10000) return 50;
    return 15;
  }, [feedAge]);

  const doExport = (sym) => {
    const url = csvUrl(sym);
    window.open(url, "_blank");
  };

  return (
    <div className="min-h-screen bg-[#0A0A0A] text-white">
      <StatusBar
        state={state}
        currentAsset={asset}
        onSimStart={async () => {
          try { await startSimulator(); toast.success("Simulator started"); }
          catch { toast.error("Failed to start simulator"); }
        }}
        onSimStop={async () => {
          try { await stopSimulator(); toast.success("Simulator stopped"); }
          catch { toast.error("Failed to stop simulator"); }
        }}
        onExport={doExport}
      />

      <div className="px-4 pt-3 pb-2 flex items-center gap-3 flex-wrap">
        <BridgeIndicator state={state} tickCount={tickCount} />
        <AssetSelector assets={assets} value={asset} onChange={setAsset} />
        <div className="border border-white/10 px-3 py-1.5 font-mono text-[11px]">
          <span className="text-white/40 text-[9px] uppercase tracking-[0.2em] mr-2">Price</span>
          <span data-testid="live-price">{lastCandle ? Number(lastCandle.close).toFixed(6) : "—"}</span>
        </div>
        <div className="border border-white/10 px-3 py-1.5 font-mono text-[11px]">
          <span className="text-white/40 text-[9px] uppercase tracking-[0.2em] mr-2">Next Candle</span>
          <span className="text-[#F59E0B]" data-testid="candle-countdown">{candleCountdown}</span>
        </div>
        <div className="border border-white/10 px-3 py-1.5 font-mono text-[11px]">
          <span className="text-white/40 text-[9px] uppercase tracking-[0.2em] mr-2">Data Q</span>
          <span className={dataQuality >= 80 ? "text-[#10B981]" : dataQuality >= 50 ? "text-[#F59E0B]" : "text-[#EF4444]"} data-testid="data-quality">
            {dataQuality}/100
          </span>
        </div>
        <div className="border border-white/10 px-3 py-1.5 font-mono text-[11px]">
          <span className="text-white/40 text-[9px] uppercase tracking-[0.2em] mr-2">Session Ticks</span>
          <span>{tickCount}</span>
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-0 border-t border-white/10">
        <div className="lg:col-span-8 border-r border-white/10">
          <div className="px-4 py-2 border-b border-white/10 flex items-center justify-between">
            <div className="text-[10px] uppercase tracking-[0.2em] text-white/50">1-Minute Candles · EMA20/50</div>
            <div className="font-mono text-[10px] text-white/40">{asset}</div>
          </div>
          <div className="p-3">
            <CandleChart candles={candles} height={380} />
          </div>
        </div>
        <div className="lg:col-span-4">
          <SignalCard signal={currentSignal} />
        </div>
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-12 gap-0 border-t border-white/10">
        <div className="lg:col-span-4 border-r border-white/10">
          <IndicatorsPanel signal={currentSignal} candle={lastCandle} />
        </div>
        <div className="lg:col-span-8">
          <SignalHistory signals={signals.filter((s) => !asset || s.asset === asset).slice(0, 20)} />
        </div>
      </div>

      <div className="border-t border-white/10">
        <Scanner rows={scannerRows} currentAsset={asset} onPick={setAsset} />
      </div>

      <footer className="px-4 py-3 border-t border-white/10 text-[10px] font-mono text-white/40 flex items-center justify-between">
        <div>OTC//SIGNAL·INTEL v1.0 — {assets.length} OTC assets tracked</div>
        <div>© Signal-only decision support · no financial advice · no trade execution</div>
      </footer>
    </div>
  );
}
