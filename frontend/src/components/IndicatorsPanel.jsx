function fmt(v, digits = 4) {
  if (v === null || v === undefined || Number.isNaN(v)) return "—";
  if (Math.abs(v) < 0.001) return v.toExponential(2);
  return Number(v).toFixed(digits);
}

function Row({ label, value, hint, color }) {
  return (
    <div className="flex items-baseline justify-between border-b border-white/5 py-1.5">
      <div className="text-[10px] uppercase tracking-[0.15em] text-white/40">{label}</div>
      <div className={`font-mono text-[12px] ${color || "text-white"}`}>{value}</div>
      {hint && <div className="ml-2 text-[9px] text-white/40 font-mono">{hint}</div>}
    </div>
  );
}

export default function IndicatorsPanel({ signal, candle }) {
  const ind = signal?.indicators || {};
  const price = candle?.close || signal?.current_price;
  const trendBull = ind.ema20 && ind.ema50 && ind.ema20 > ind.ema50;
  return (
    <div className="border border-white/10 bg-[#111111] p-3 h-full" data-testid="indicators-panel">
      <div className="text-[10px] uppercase tracking-[0.2em] text-white/50 mb-1">Indicators</div>
      <Row label="Price" value={fmt(price, 5)} />
      <Row label="EMA20" value={fmt(ind.ema20, 5)} color={trendBull ? "text-[#10B981]" : "text-[#EF4444]"} />
      <Row label="EMA50" value={fmt(ind.ema50, 5)} />
      <Row label="RSI 14" value={fmt(ind.rsi14, 1)}
        color={ind.rsi14 > 70 ? "text-[#EF4444]" : ind.rsi14 < 30 ? "text-[#10B981]" : "text-white"} />
      <Row label="MACD hist" value={fmt(ind.macd_hist, 6)}
        color={ind.macd_hist > 0 ? "text-[#10B981]" : ind.macd_hist < 0 ? "text-[#EF4444]" : "text-white"} />
      <Row label="ATR 14" value={fmt(ind.atr14, 6)} />
      <Row label="ATR pct" value={fmt((ind.atr_pct || 0) * 100, 0) + "%"} />
      <Row label="BB width" value={fmt(ind.bb_width, 5)} />
      <Row label="Supertrend" value={ind.supertrend === 1 ? "BULL" : ind.supertrend === -1 ? "BEAR" : "—"}
        color={ind.supertrend === 1 ? "text-[#10B981]" : ind.supertrend === -1 ? "text-[#EF4444]" : "text-white"} />
      <Row label="ADX" value={fmt(ind.adx, 1)} />
    </div>
  );
}
