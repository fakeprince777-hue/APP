import { Link } from "react-router-dom";

function pill(status) {
  if (status === "live") return "bg-[#10B981] text-black";
  if (status === "simulated") return "bg-[#3B82F6] text-white";
  if (status === "stalled") return "bg-[#F59E0B] text-black";
  return "bg-[#EF4444] text-white";
}

export default function StatusBar({ state, onSimStart, onSimStop, currentAsset, onExport }) {
  const s = state?.bridge || {};
  return (
    <div className="border-b border-white/10 bg-[#0A0A0A]">
      <div className="bg-black text-[#F59E0B] font-mono text-[10px] uppercase tracking-[0.25em] text-center py-1 border-b border-[#F59E0B]/40" data-testid="signal-only-banner">
        SIGNAL-ONLY MODE • This platform never places trades • No martingale • Operator decision support
      </div>
      <div className="flex items-center gap-3 px-4 py-2 text-[11px] font-mono">
        <div className="font-bold tracking-[0.25em] text-white uppercase text-[11px] mr-2">OTC//SIGNAL·INTEL</div>
        <span className={`px-2 py-[2px] text-[10px] uppercase tracking-[0.2em] ${pill(s.status)}`} data-testid="bridge-status-pill">
          {s.status || "boot"}
        </span>
        <div className="text-white/40">
          mode <span className="text-white" data-testid="bridge-mode">{s.mode || "IDLE"}</span>
        </div>
        <div className="text-white/40 truncate max-w-[220px]">
          ws <span className="text-white" title={s.ws_url}>{s.ws_url ? shorten(s.ws_url) : "—"}</span>
        </div>
        <div className="text-white/40">
          lat <span className="text-white">{s.last_frame_age_ms >= 0 ? s.last_frame_age_ms + "ms" : "—"}</span>
        </div>
        <div className="text-white/40">
          ticks <span className="text-white">{s.total_ticks || 0}</span>
        </div>
        <div className="text-white/40">
          signals <span className="text-white">{s.total_signals || 0}</span>
        </div>
        <div className="ml-auto flex items-center gap-2">
          <Link
            to="/bridge"
            className="border border-white/15 px-2 py-1 hover:border-white/40 text-white/80"
            data-testid="install-bridge-link"
          >Install Bridge</Link>
          <button
            onClick={onSimStart}
            className="border border-white/15 px-2 py-1 hover:border-[#10B981] text-white/80"
            data-testid="sim-start-button"
          >Start Sim</button>
          <button
            onClick={onSimStop}
            className="border border-white/15 px-2 py-1 hover:border-[#EF4444] text-white/80"
            data-testid="sim-stop-button"
          >Stop Sim</button>
          <button
            onClick={() => currentAsset && onExport(currentAsset)}
            disabled={!currentAsset}
            className="border border-white/15 px-2 py-1 hover:border-white/60 text-white/80 disabled:opacity-40"
            data-testid="export-csv-button"
          >Export CSV</button>
        </div>
      </div>
    </div>
  );
}

function shorten(u) {
  try {
    const url = new URL(u);
    return url.host + url.pathname.split("/").slice(0, 2).join("/");
  } catch { return String(u).slice(0, 40); }
}
