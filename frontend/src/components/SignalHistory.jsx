function tierBadge(tier) {
  switch (tier) {
    case "PREMIUM": return "bg-[#8B5CF6] text-white";
    case "HIGH": return "bg-[#3B82F6] text-white";
    case "MEDIUM": return "bg-[#F59E0B] text-black";
    default: return "border border-white/25 text-white/60";
  }
}

function dirColor(dir) {
  if (dir === "UP") return "text-[#10B981]";
  if (dir === "DOWN") return "text-[#EF4444]";
  return "text-[#F59E0B]";
}

function fmtT(ms) {
  if (!ms) return "—";
  return new Date(ms).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit", second: "2-digit" });
}

export default function SignalHistory({ signals = [] }) {
  return (
    <div className="border border-white/10 bg-[#111111]" data-testid="signal-history">
      <div className="px-3 py-2 border-b border-white/10 flex items-center justify-between">
        <div className="text-[10px] uppercase tracking-[0.2em] text-white/50">Signal History</div>
        <div className="text-[10px] font-mono text-white/40">{signals.length} events</div>
      </div>
      <div className="max-h-[320px] overflow-auto">
        <table className="w-full font-mono text-[11px]">
          <thead className="text-white/40 uppercase text-[9px] tracking-[0.15em] sticky top-0 bg-[#111111]">
            <tr>
              <th className="text-left px-3 py-1.5">Time</th>
              <th className="text-left px-3">Asset</th>
              <th className="text-left px-3">Dir</th>
              <th className="text-right px-3">Conf</th>
              <th className="text-left px-3">Tier</th>
              <th className="text-right px-3">Entry</th>
              <th className="text-right px-3">Regime</th>
            </tr>
          </thead>
          <tbody>
            {signals.length === 0 && (
              <tr><td colSpan={7} className="text-center py-6 text-white/30">No signals yet</td></tr>
            )}
            {signals.map((s) => (
              <tr key={s.signal_id} className="border-t border-white/5 hover:bg-white/[0.02]" data-testid={`signal-row-${s.signal_id}`}>
                <td className="px-3 py-1 text-white/70">{fmtT(s.generated_at)}</td>
                <td className="px-3 text-white/80 truncate max-w-[110px]">{s.asset}</td>
                <td className={`px-3 font-bold ${dirColor(s.direction)}`}>{s.direction}</td>
                <td className="px-3 text-right text-white">{s.confidence}</td>
                <td className="px-3"><span className={`px-1.5 py-[1px] text-[9px] ${tierBadge(s.tier)}`}>{s.tier}</span></td>
                <td className="px-3 text-right text-white/70">{Number(s.entry_price).toFixed(5)}</td>
                <td className="px-3 text-right text-white/50 truncate max-w-[120px]">{s.regime}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
