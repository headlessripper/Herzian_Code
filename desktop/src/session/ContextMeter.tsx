import { useState } from "react";
import { useSessions } from "@/store/sessions";

const k = (n: number) => (n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n));

/**
 * How full the cortex's context window is. Alpha keeps it from filling on its own: old tool output goes to disk
 * (recalled by id when needed), and at the compaction line the oldest turns fold into a summary, with no model call.
 */
export function ContextMeter({ sessionId }: { sessionId: string }) {
  const ctx = useSessions(s => s.open[sessionId]?.context);
  const [open, setOpen] = useState(false);
  if (!ctx || !ctx.window) return null;
  const pct = Math.min(100, Math.round((ctx.used / ctx.window) * 100));
  const tone = pct >= 85 ? "var(--red, #e5484d)" : pct >= 65 ? "var(--amber, #f5a524)" : "var(--acc)";
  const r = 8, c = 2 * Math.PI * r;
  return (
    <span className="ctx-meter" onMouseLeave={() => setOpen(false)}>
      <button type="button" className="ctx-btn" aria-label={`Context ${pct}% full`} aria-expanded={open}
        title={`${k(ctx.used)} of ${k(ctx.window)} tokens`} onClick={() => setOpen(o => !o)}>
        <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden>
          <circle cx="10" cy="10" r={r} fill="none" stroke="var(--line-2)" strokeWidth="2.5" />
          <circle cx="10" cy="10" r={r} fill="none" stroke={tone} strokeWidth="2.5" strokeLinecap="round"
            strokeDasharray={`${(pct / 100) * c} ${c}`} transform="rotate(-90 10 10)" />
        </svg>
        <span className="mono">{pct}%</span>
      </button>
      {open && (
        <div className="ctx-pop" role="dialog" aria-label="Context window">
          <b>Context window</b>
          <div className="ctx-bar"><i style={{ width: `${pct}%`, background: tone }} /></div>
          <span className="row" style={{ justifyContent: "space-between" }}><span>In use</span><span className="mono">{k(ctx.used)} / {k(ctx.window)}</span></span>
          <span className="row" style={{ justifyContent: "space-between" }}><span>Left</span><span className="mono">{k(Math.max(0, ctx.window - ctx.used))}</span></span>
          <span className="row" style={{ justifyContent: "space-between" }}><span>Auto-compactions</span><span className="mono">{ctx.compactions}</span></span>
          <span className="row" style={{ justifyContent: "space-between" }}><span>Kept out (saved to memory)</span><span className="mono">{k(ctx.saved)}</span></span>
          <span className="row" style={{ justifyContent: "space-between" }}><span>Tokens spent this session</span><span className="mono">{k(ctx.spent)}</span></span>
          <span className="dim" style={{ fontSize: 11.5 }}>Old tool output is stored on disk and recalled by id when needed. At 70% the oldest turns fold into a summary, without a model call.</span>
        </div>
      )}
    </span>
  );
}
