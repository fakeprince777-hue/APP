import { useEffect, useState } from "react";

function tierBadge(tier) {
  switch (tier) {
    case "PREMIUM": return "bg-[#8B5CF6] text-white";
    case "HIGH": return "bg-[#3B82F6] text-white";
    case "MEDIUM": return "bg-[#F59E0B] text-black";
    case "WARMUP": return "bg-white/10 text-white/50";
    default: return "border border-white/25 text-white/60";
  }
}

function dirColor(dir) {
  if (dir === "UP") return "text-[#10B981]";
  if (dir === "DOWN") return "text-[#EF4444]";
  return "text-white/40";
}

function countdown(ms) {
  const rem = Math.max(0, ms - Date.now());
  const s = Math.floor(rem / 1000);
  return `${String(Math.floor(s / 60)).padStart(2, "0")}:${String(s % 60).padStart(2, "0")}`;
}

export default function Scanner({ rows = [], onPick, currentAsset }) {
  const [_, setTick] = useState(0);
  useEffect(() => { const id = setInterval(() => setTick((n) => n + 1), 500); return () => clearInterval(id); }, []);

  const [filter, setFilter] = useState("all");
  const filtered = rows.filter((r) => {
    if (filter === "signals") return r.direction !== "WAIT" && r.tier !== "WARMUP";
    if (filter === "premium") return r.tier === "PREMIUM" || r.tier === "HIGH";
    return true;
  });

  const stats = {
    live: rows.filter((r) => r.tier !== "WARMUP").length,
    premium: rows.filter((r) => r.tier === "PREMIUM").length,
    high: rows.filter((r) => r.tier === "HIGH").length,
    medium: rows.filter((r) => r.tier === "MEDIUM").length,
    warmup: rows.filter((r) => r.tier === "WARMUP").length,
  };

  return (
    <div className="border border-white/10 bg-[#111111]" data-testid="scanner">
      <div className="px-3 py-2 border-b border-white/10 flex items-center gap-3">
        <div className="text-[10px] uppercase tracking-[0.2em] text-white/50">Multi-Asset Scanner</div>
        <div className="ml-auto flex items-center gap-3 font-mono text-[10px] text-white/50">
          <span><span className="text-[#8B5CF6] font-bold">{stats.premium}</span> premium</span>
          <span><span className="text-[#3B82F6] font-bold">{stats.high}</span> high</span>
          <span><span className="text-[#F59E0B] font-bold">{stats.medium}</span> med</span>
          <span className="text-white/30">{stats.warmup} warmup</span>
        </div>
        <div className="flex items-center gap-1">
          {["all", "signals", "premium"].map((f) => (
            <button
              key={f}
              onClick={() => setFilter(f)}
              data-testid={`scanner-filter-${f}`}
              className={`text-[10px] font-mono px-2 py-[2px] border rounded-none ${filter === f ? "border-white/60 text-white" : "border-white/10 text-white/40 hover:text-white/70"}`}
            >
              {f}
            </button>
          ))}
        </div>
      </div>
      <div className="max-h-[380px] overflow-auto">
        <table className="w-full font-mono text-[11px]">
          <thead className="text-white/40 uppercase text-[9px] tracking-[0.15em] sticky top-0 bg-[#111111]">
            <tr>
              <th className="text-left px-3 py-1.5">Asset</th>
              <th className="text-left px-2">Dir</th>
              <th className="text-right px-2">Conf</th>
              <th className="text-left px-2">Tier</th>
              <th className="text-right px-2">Price</th>
              <th className="text-left px-2">Regime</th>
              <th className="text-right px-2">Enters in</th>
              <th className="text-left px-3">Reason</th>
            </tr>
          </thead>
          <tbody>
            {filtered.length === 0 && (
              <tr><td colSpan={8} className="text-center py-6 text-white/30">No matches</td></tr>
            )}
            {filtered.map((r) => (
              <tr
                key={r.asset}
                onClick={() => onPick && onPick(r.asset)}
                data-testid={`scanner-row-${r.asset}`}
                className={`border-t border-white/5 cursor-pointer hover:bg-white/[0.03] ${currentAsset === r.asset ? "bg-white/[0.05]" : ""}`}
              >
                <td className="px-3 py-1 text-white/80 truncate max-w-[120px]" title={r.asset}>{r.asset}</td>
                <td className={`px-2 font-bold ${dirColor(r.direction)}`}>{r.direction}</td>
                <td className="px-2 text-right text-white">{r.confidence || "—"}</td>
                <td className="px-2"><span className={`px-1.5 py-[1px] text-[9px] ${tierBadge(r.tier)}`}>{r.tier}</span></td>
                <td className="px-2 text-right text-white/70">{r.last_price ? Number(r.last_price).toFixed(5) : "—"}</td>
                <td className="px-2 text-white/50 truncate max-w-[110px]">{r.regime || "—"}</td>
                <td className={`px-2 text-right ${dirColor(r.direction)}`}>
                  {r.entry_time ? countdown(r.entry_time) : "—"}
                </td>
                <td className="px-3 text-white/60 truncate max-w-[280px]" title={r.reason}>{r.reason || "—"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
