import { useEffect, useMemo, useState } from "react";
import {
  ResponsiveContainer, LineChart, Line, XAxis, YAxis, Tooltip, ReferenceLine, CartesianGrid,
} from "recharts";

function ema(values, period) {
  const k = 2 / (period + 1);
  const out = new Array(values.length).fill(null);
  if (values.length < period) return out;
  let prev = values.slice(0, period).reduce((a, b) => a + b, 0) / period;
  out[period - 1] = prev;
  for (let i = period; i < values.length; i++) {
    prev = values[i] * k + prev * (1 - k);
    out[i] = prev;
  }
  return out;
}

export default function CandleChart({ candles = [], height = 340 }) {
  const data = useMemo(() => {
    const closes = candles.map((c) => c.close);
    const e20 = ema(closes, 20);
    const e50 = ema(closes, 50);
    return candles.map((c, i) => ({
      t: c.open_time,
      time: new Date(c.open_time).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" }),
      close: c.close,
      high: c.high,
      low: c.low,
      open: c.open,
      dir: c.close >= c.open ? 1 : 0,
      ema20: e20[i],
      ema50: e50[i],
    }));
  }, [candles]);

  const last = data[data.length - 1];

  return (
    <div className="w-full" data-testid="candle-chart" style={{ height }}>
      <ResponsiveContainer width="100%" height="100%">
        <LineChart data={data} margin={{ top: 10, right: 12, left: 0, bottom: 0 }}>
          <CartesianGrid stroke="rgba(255,255,255,0.06)" strokeDasharray="0" />
          <XAxis
            dataKey="time"
            stroke="rgba(255,255,255,0.35)"
            tick={{ fontSize: 10, fontFamily: "JetBrains Mono, monospace" }}
            interval="preserveStartEnd"
            minTickGap={40}
          />
          <YAxis
            domain={["auto", "auto"]}
            stroke="rgba(255,255,255,0.35)"
            tick={{ fontSize: 10, fontFamily: "JetBrains Mono, monospace" }}
            width={70}
            tickFormatter={(v) => (typeof v === "number" ? v.toFixed(v > 10 ? 2 : 5) : v)}
          />
          <Tooltip
            contentStyle={{ background: "#0A0A0A", border: "1px solid rgba(255,255,255,0.14)", borderRadius: 2, fontFamily: "JetBrains Mono, monospace", fontSize: 11 }}
            labelStyle={{ color: "#F59E0B" }}
            formatter={(v) => (typeof v === "number" ? v.toFixed(6) : v)}
          />
          <Line dataKey="close" stroke="#FFFFFF" strokeWidth={1.4} dot={false} isAnimationActive={false} name="close" />
          <Line dataKey="ema20" stroke="#3B82F6" strokeWidth={1} dot={false} isAnimationActive={false} name="EMA20" />
          <Line dataKey="ema50" stroke="#F59E0B" strokeWidth={1} dot={false} isAnimationActive={false} name="EMA50" />
          {last && <ReferenceLine y={last.close} stroke="rgba(255,255,255,0.25)" strokeDasharray="2 3" />}
        </LineChart>
      </ResponsiveContainer>
    </div>
  );
}
