import type { Criterion, Mission, MissionRuntime } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { useUi } from "@/store/ui";

function Crit({ c }: { c: Criterion }) {
  const cls = c.last === "pass" ? "pass" : c.last === "fail" ? "fail" : "";
  return (
    <span className={`crit ${cls}`} title={c.command}>
      {c.last === "pass" ? <Icon name="check" size={13} /> : c.last === "fail" ? <Icon name="x" size={13} />
        : <span className="crit-open" />}
      {c.label}
    </span>
  );
}

const PHASES = ["understand", "plan", "act", "verify", "complete"] as const;

/** What the harness is doing for the model right now: its phase, the skills it follows, memory, context, loops caught,
 *  big attachments read in parts and specialists it waits for. Only what has something to say is shown. */
export function RuntimeRow({ r }: { r?: MissionRuntime }) {
  if (!r) return null;
  const p = r.progress, mem = r.memory, ctx = r.context;
  const waiting = (r.specialists?.live ?? []).filter(j => j.state === "loading" || j.state === "waiting_for_resources" || j.state === "running");
  const items: JSX.Element[] = [];
  if (r.phase) items.push(
    <span key="phase" className="row" style={{ gap: 3 }} title="understand → plan → act → verify → complete">
      {PHASES.map(ph => <span key={ph} className={`crit${ph === r.phase ? " pass" : ""}`} style={{ padding: "1px 6px", fontSize: 11.5 }}>{ph}</span>)}
    </span>);
  for (const s of r.skills?.active ?? []) items.push(
    <span key={`sk-${s}`} className="crit pass" title={r.skills?.enforced.includes(s) ? "its required steps were enforced" : "active skill"}>
      <Icon name="check" size={12} />{s}{r.skills?.enforced.includes(s) ? " · enforced" : ""}</span>);
  if (mem && mem.recalls > 0) items.push(<span key="mem" className="cx" title="memory recalls / memories found">memory {mem.recalls}× · {mem.hits} found</span>);
  if (ctx && (ctx.compactions > 0 || ctx.forced > 0)) items.push(
    <span key="ctx" className="cx" title={`window ${ctx.window.toLocaleString()} tokens`}>context kept in window · {ctx.compactions} compactions{ctx.forced ? ` · ${ctx.forced} cut` : ""}</span>);
  if (p && (p.repeats > 0 || p.warnings > 0 || p.semantic > 0)) items.push(
    <span key="loop" className={`crit${p.warnings ? " fail" : ""}`} title="repeated reads served from memory / same information again / strategy checks">
      loops caught: {p.repeats} repeats · {p.semantic} same-info · {p.warnings} strategy checks</span>);
  for (const a of r.artifacts ?? []) items.push(
    <span key={`a-${a.id}`} className="cx" title={`${a.chars.toLocaleString()} characters, read in parts`}><Icon name="file" size={12} /> {a.name} · {a.parts} parts</span>);
  for (const j of waiting) items.push(
    <span key={`sp-${j.id}`} className="crit" title={j.error || undefined}>{j.role}: {j.state.replace(/_/g, " ")}</span>);
  if (!items.length) return null;
  return <div className="row wrap runtime-row" style={{ gap: 6, fontSize: 12 }} aria-label="What the harness is doing">{items}</div>;
}

/** The first thing you read: the objective in your words, the done-when checks, the plan and where it is now. */
export function MissionBar({ sessionId, m, done, onOpen, compact = false, onFold }: {
  sessionId: string; m: Mission; done: boolean; onOpen: () => void; compact?: boolean; onFold?: (folded: boolean) => void;
}) {
  const go = useUi(s => s.go);
  const steps = m.plan.steps.map((_, i) => (i < m.plan.current - (done ? 0 : 1) ? "d" : i === m.plan.current - 1 && !done ? "n" : ""));
  const passed = m.criteria.filter(c => c.last === "pass").length;
  const fold = onFold && (
    <button type="button" className="ib sm mission-fold" aria-label={compact ? "Unfold the mission" : "Fold the mission"}
      aria-expanded={!compact} onClick={() => onFold(!compact)}>
      <Icon name="down" size={15} style={{ transform: compact ? undefined : "rotate(180deg)" }} />
    </button>
  );
  if (compact) {
    return (
      <section className="mission compact" aria-label="Mission">
        <button type="button" className="mission-open" onClick={onOpen} aria-label="Mission: open the job record">
          <span className="label" style={{ color: "var(--acc-3)" }}>{done ? "Done" : m.plan.steps.length ? `Step ${m.plan.current}/${m.plan.steps.length}` : `Step ${m.step}/${m.maxSteps}`}</span>
          <span className="goal">{m.objective}</span>
        </button>
        {m.criteria.length > 0 && <span className={`crit ${passed === m.criteria.length ? "pass" : ""}`}>{passed}/{m.criteria.length} checks</span>}
        <div className="steps" aria-label="Plan progress">{steps.map((c, i) => <i key={i} className={c} title={m.plan.steps[i]} />)}</div>
        {fold}
      </section>
    );
  }
  return (
    <section className="mission" aria-label="Mission">
      <button type="button" className="mission-open" onClick={onOpen} aria-label="Mission: open the job record">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <span className="label" style={{ color: "var(--acc-3)" }}>Mission &middot; {done ? "done" : `step ${m.plan.current} of ${m.plan.steps.length}`}</span>
          <div className="meta"><span>step {m.step}/{m.maxSteps}</span><span>plan {m.plan.current}/{m.plan.steps.length}</span></div>
        </div>
        <h2 className="goal">{m.objective}</h2>
      </button>
      {fold}
      <div className="row wrap">{m.criteria.map(c => <Crit key={c.id} c={c} />)}</div>
      <RuntimeRow r={m.runtime} />
      <div className="col" style={{ gap: 8 }}>
        <div className="steps" aria-label="Plan progress">{steps.map((c, i) => <i key={i} className={c} title={m.plan.steps[i]} />)}</div>
        <div className="now">
          {done ? (
            <>{m.now} &middot; {m.counts.decisions} decisions</>
          ) : (
            <>
              Now: <b style={{ color: "var(--text)", fontWeight: 500 }}>{m.now}</b> &middot; {m.counts.decisions} decisions &middot; {m.counts.constraints} constraint{m.counts.constraints === 1 ? "" : "s"}
              {m.counts.specialists > 0 && (
                <> &middot; <button type="button" className="linkish" onClick={() => go({ view: "agents", sessionId })}>{m.counts.specialists} specialists out</button></>
              )}
            </>
          )}
        </div>
      </div>
    </section>
  );
}
