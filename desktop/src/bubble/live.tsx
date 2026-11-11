import { useEffect, useRef, useState } from "react";

/** Calls `load` now and every `ms` while mounted; keeps the last `keep` results for sparklines. */
export function usePoll<T>(load: () => Promise<T>, ms: number, keep = 1): { data: T | null; history: T[]; error: string | null } {
  const [state, setState] = useState<{ data: T | null; history: T[]; error: string | null }>({ data: null, history: [], error: null });
  const fn = useRef(load);
  fn.current = load;
  useEffect(() => {
    let gone = false;
    const tick = () => fn.current().then(
      d => { if (!gone) setState(s => ({ data: d, history: [...s.history, d].slice(-keep), error: null })); },
      e => { if (!gone) setState(s => ({ ...s, error: String((e as Error)?.message ?? e) })); });
    tick();
    const t = setInterval(tick, ms);
    return () => { gone = true; clearInterval(t); };
  }, [ms, keep]);
  return state;
}

/** A small line of the last values (0..max), drawn as an SVG path with a soft fill. */
export function Sparkline({ values, max = 100, color = "var(--acc)", label }: { values: (number | null)[]; max?: number; color?: string; label: string }) {
  const w = 120, h = 30;
  const pts = values.map((v, i) => [values.length < 2 ? w : (i / (values.length - 1)) * w, h - (Math.max(0, Math.min(max, v ?? 0)) / max) * (h - 2) - 1]);
  const line = pts.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join(" ");
  return (
    <svg className="spark" viewBox={`0 0 ${w} ${h}`} preserveAspectRatio="none" role="img" aria-label={label}>
      {pts.length > 1 && <path d={`${line} L${w},${h} L0,${h} Z`} fill={color} opacity={0.14} />}
      {pts.length > 1 && <path d={line} fill="none" stroke={color} strokeWidth={1.6} vectorEffect="non-scaling-stroke" />}
    </svg>
  );
}

/** A gauge tile: label, value, sparkline and a bar. */
export function Gauge({ label, value, unit = "%", pct, history, color, sub }: {
  label: string; value: string; unit?: string; pct: number | null; history: (number | null)[]; color: string; sub?: string;
}) {
  return (
    <div className="gauge">
      <div className="g-top"><span className="g-label">{label}</span><span className="g-val mono">{value}<small>{unit}</small></span></div>
      <Sparkline values={history} color={color} label={`${label} over the last minute`} />
      <div className="bar thin"><i style={{ width: `${Math.max(0, Math.min(100, pct ?? 0))}%`, background: color }} /></div>
      {sub && <div className="g-sub">{sub}</div>}
    </div>
  );
}

export const gb = (mb: number | undefined | null) => (mb == null ? "?" : mb >= 10240 ? `${Math.round(mb / 1024)}` : (mb / 1024).toFixed(1));
export const since = (s: number | null) => {
  if (s == null) return "";
  const d = Math.floor(s / 86400), h = Math.floor((s % 86400) / 3600), m = Math.floor((s % 3600) / 60);
  return d ? `${d}d ${h}h` : h ? `${h}h ${m}m` : `${m}m`;
};
export const ago = (t: number) => {
  const s = Math.max(0, Date.now() / 1000 - t);
  return s < 60 ? "just now" : s < 3600 ? `${Math.floor(s / 60)} min ago` : s < 86400 ? `${Math.floor(s / 3600)} h ago` : `${Math.floor(s / 86400)} d ago`;
};
