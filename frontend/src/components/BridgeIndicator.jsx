import { useEffect, useState } from "react";

export default function BridgeIndicator({ state, tickCount }) {
  const s = state?.bridge || {};
  const diag = s.diag || {};
  const [pulse, setPulse] = useState(false);
  const [lastTicks, setLastTicks] = useState(tickCount);
  const [rate, setRate] = useState(0);

  // Pulse animation when new tick arrives
  useEffect(() => {
    if (tickCount > lastTicks) {
      setPulse(true);
      const id = setTimeout(() => setPulse(false), 220);
      return () => clearTimeout(id);
    }
  }, [tickCount, lastTicks]);

  // Compute rate ticks/sec over 5s window
  useEffect(() => {
    const id = setInterval(() => {
      setRate(Math.round((tickCount - lastTicks) / 5 * 10) / 10);
      setLastTicks(tickCount);
    }, 5000);
    return () => clearInterval(id);
  }, [tickCount, lastTicks]);

  let color = "#EF4444";
  let label = "DISCONNECTED";
  let sub = "Install userscript on Pocket Option";
  const age = s.last_frame_age_ms;

  if (s.mode === "BRIDGE" && age >= 0 && age < 5000) {
    color = "#10B981"; label = "BRIDGE LIVE";
    sub = `${s.total_ticks || 0} ticks · ${rate}/s · ${s.current_asset || "—"}`;
  } else if (s.mode === "BRIDGE" && age >= 5000 && age < 20000) {
    color = "#F59E0B"; label = "BRIDGE STALLED";
    sub = `no ticks for ${Math.floor(age/1000)}s`;
  } else if (s.mode === "SIMULATED") {
    color = "#3B82F6"; label = "SIMULATED";
    sub = `${s.total_ticks || 0} synthetic ticks`;
  } else {
    sub = "Waiting for userscript ticks…";
  }

  return (
    <div
      data-testid="bridge-indicator"
      className="flex items-center gap-3 border px-3 py-1.5 font-mono text-[11px]"
      style={{ borderColor: color + "55", background: color + "0F" }}
    >
      <span
        className="inline-block w-2.5 h-2.5 rounded-full"
        style={{
          background: color,
          boxShadow: pulse ? `0 0 12px ${color}` : `0 0 3px ${color}80`,
          transition: "box-shadow 120ms ease-out",
        }}
      />
      <div className="flex flex-col leading-tight">
        <div className="font-bold tracking-[0.18em] text-[11px]" style={{ color }} data-testid="bridge-indicator-label">
          {label}
        </div>
        <div className="text-white/60 text-[10px]" data-testid="bridge-indicator-sub">{sub}</div>
      </div>
      {diag && (diag.raw > 0 || diag.dom_ticks > 0) && (
        <div className="ml-2 pl-3 border-l border-white/10 text-[9px] text-white/40">
          <div>ws {diag.ticks_extracted || 0} / {diag.raw || 0} raw</div>
          <div>dom {diag.dom_ticks || 0}</div>
        </div>
      )}
    </div>
  );
}
