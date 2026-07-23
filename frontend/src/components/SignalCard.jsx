import { useEffect, useState } from "react";

function fmtTime(ms) {
  if (!ms) return "—";
  return new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

function tierColor(tier) {
  switch (tier) {
    case "PREMIUM": return "bg-[#8B5CF6] text-white";
    case "HIGH": return "bg-[#3B82F6] text-white";
    case "MEDIUM": return "bg-[#F59E0B] text-black";
    default: return "border border-white/25 text-white/70";
  }
}

function dirColor(dir) {
  if (dir === "UP") return "text-[#10B981]";
  if (dir === "DOWN") return "text-[#EF4444]";
  return "text-[#F59E0B]";
}

export default function SignalCard({ signal }) {
  const [countdown, setCountdown] = useState("--:--");

  useEffect(() => {
    if (!signal || !signal.entry_time) return;
    const tick = () => {
      const ms = signal.entry_time - Date.now();
      if (ms <= 0) { setCountdown("00:00"); return; }
      const s = Math.floor(ms / 1000);
      const mm = String(Math.floor(s / 60)).padStart(2, "0");
      const ss = String(s % 60).padStart(2, "0");
      setCountdown(`${mm}:${ss}`);
    };
    tick();
    const id = setInterval(tick, 250);
    return () => clearInterval(id);
  }, [signal]);

  if (!signal) {
    return (
      <div className="border border-white/10 p-4 bg-[#111111] h-full" data-testid="signal-card-empty">
        <div className="text-[10px] uppercase tracking-[0.2em] text-white/50">Signal Intelligence</div>
        <div className="mt-8 text-center text-white/40 font-mono text-sm">Awaiting first closed candle…</div>
      </div>
    );
  }

  const isWait = signal.direction === "WAIT";
  return (
    <div className="border border-white/10 p-4 bg-[#111111] h-full" data-testid="signal-card">
      <div className="flex items-center justify-between">
        <div className="text-[10px] uppercase tracking-[0.2em] text-white/50">Signal Intelligence</div>
        <span className={`text-[10px] px-2 py-[2px] font-mono ${tierColor(signal.tier)}`} data-testid="signal-tier">
          {signal.tier}
        </span>
      </div>

      <div className="mt-3 flex items-baseline gap-3">
        <div className={`font-mono text-4xl font-bold tracking-tight ${dirColor(signal.direction)}`} data-testid="signal-direction">
          {signal.direction}
        </div>
        <div className="font-mono text-2xl text-white/90" data-testid="signal-confidence">
          {signal.confidence}<span className="text-white/40 text-base">%</span>
        </div>
      </div>

      <div className="mt-3 text-[11px] text-white/60 font-mono truncate" title={signal.asset}>{signal.asset}</div>
      <div className="text-[11px] text-white/50 font-mono">{signal.regime}</div>

      <div className="mt-4 grid grid-cols-2 gap-y-1 font-mono text-[11px]">
        <div className="text-white/40">Entry</div>
        <div className="text-right text-white" data-testid="signal-entry-time">{fmtTime(signal.entry_time)}</div>
        <div className="text-white/40">Expiry</div>
        <div className="text-right text-white">{fmtTime(signal.expiry_time)}</div>
        <div className="text-white/40">Countdown</div>
        <div className={`text-right ${dirColor(signal.direction)}`} data-testid="signal-countdown">{countdown}</div>
        <div className="text-white/40">Entry Price</div>
        <div className="text-right text-white">{Number(signal.entry_price).toFixed(6)}</div>
        <div className="text-white/40">Data Quality</div>
        <div className="text-right text-white">{signal.data_quality}/100</div>
      </div>

      <div className="mt-3 border-t border-white/10 pt-2">
        <div className="text-[9px] uppercase tracking-[0.2em] text-white/40">Reason</div>
        <div className="text-[11px] text-white/70 font-mono leading-relaxed line-clamp-3" data-testid="signal-reason">
          {signal.reason || "—"}
        </div>
      </div>

      <div className="mt-2 flex flex-wrap gap-1">
        {(signal.passed || []).slice(0, 6).map((p, i) => (
          <span key={i} className="text-[9px] font-mono px-[6px] py-[1px] border border-[#10B981]/40 text-[#10B981]">{p}</span>
        ))}
      </div>

      <div className="mt-3 text-[9px] text-white/30 font-mono truncate" title={signal.signal_id}>{signal.signal_id}</div>

      {isWait && (
        <div className="mt-2 text-[10px] font-mono text-[#F59E0B]">WAIT — rejection reasons: {(signal.failed || []).slice(0, 3).join(", ") || "confidence < 72"}</div>
      )}
    </div>
  );
}
