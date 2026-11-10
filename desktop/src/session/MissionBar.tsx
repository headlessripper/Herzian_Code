import type { Criterion, Mission } from "@/contract/types";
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

/** The first thing you read: the objective in your words, the done-when checks, the plan and where it is now. */
export function MissionBar({ sessionId, m, done, onOpen }: { sessionId: string; m: Mission; done: boolean; onOpen: () => void }) {
  const go = useUi(s => s.go);
  const steps = m.plan.steps.map((_, i) => (i < m.plan.current - (done ? 0 : 1) ? "d" : i === m.plan.current - 1 && !done ? "n" : ""));
  return (
    <section className="mission" aria-label="Mission">
      <button type="button" className="mission-open" onClick={onOpen} aria-label="Mission: open the job record">
        <div className="row" style={{ justifyContent: "space-between" }}>
          <span className="label" style={{ color: "var(--acc-3)" }}>Mission &middot; {done ? "done" : `step ${m.plan.current} of ${m.plan.steps.length}`}</span>
          <div className="meta"><span>step {m.step}/{m.maxSteps}</span><span>plan {m.plan.current}/{m.plan.steps.length}</span></div>
        </div>
        <h2 className="goal">{m.objective}</h2>
      </button>
      <div className="row wrap">{m.criteria.map(c => <Crit key={c.id} c={c} />)}</div>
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
