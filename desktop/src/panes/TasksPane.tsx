import { useState } from "react";
import type { BgTask } from "@/contract/types";
import { Icon, type IconName } from "@/lib/icons";
import { useSetting } from "@/bubble/useSetting";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { tasksFor, useLiveTasks, useTasks } from "@/store/tasks";
import { useUi } from "@/store/ui";

const ICON: Record<BgTask["kind"], IconName> = { session: "sparkles", server: "terminal", tests: "terminal", watcher: "eye", subagent: "workflow", download: "download", scheduled: "moon" };
const DOT: Record<BgTask["status"], string> = { running: "run", waiting: "wait", done: "done", failed: "fail", stopped: "", scheduled: "" };

/** "step 6 of 30" or "3.1 of 4.7 GB" -> percent. */
function pct(detail: string) {
  const m = detail.match(/(\d+(?:\.\d+)?) of (\d+(?:\.\d+)?)/);
  return m ? Math.min(100, Math.round((Number(m[1]) / Number(m[2])) * 100)) : null;
}

function TaskRow({ t }: { t: BgTask }) {
  const c = useBackend();
  const [open, setOpen] = useState(false);
  const p = t.status === "running" ? pct(t.detail) : null;
  const color = t.status === "scheduled" ? "var(--acc-3)" : t.status === "running" ? "var(--mind)" : "var(--text-3)";
  return (
    <div className="li" style={{ alignItems: "center", flexWrap: "wrap" }}>
      <span className="ic" style={{ width: 32, height: 32, borderRadius: 9, background: "var(--raised)", display: "grid", placeItems: "center", color, flex: "none" }}>
        <Icon name={ICON[t.kind]} size={16} />
      </span>
      <div className="t">
        <button type="button" className="row" style={{ textAlign: "left", border: 0, background: "none", padding: 0, color: "inherit", font: "inherit", cursor: "pointer" }} aria-label={`Show output of ${t.title}`} aria-expanded={open} onClick={() => setOpen(o => !o)}>
          <span className={`dot ${DOT[t.status]}`} />{t.title}
        </button>
        <div>{t.status === "stopped" ? "stopped" : t.detail}</div>
        {p != null && <div className="bar" style={{ marginTop: 8 }}><i style={{ width: `${p}%` }} /></div>}
      </div>
      {t.status === "running" && (
        <>
          <button type="button" role="switch" aria-checked={t.keepAwake} aria-label={`Keep awake while ${t.title} runs`} title="Keep awake while this runs"
            className={t.keepAwake ? "switch on" : "switch"} onClick={() => void c.call("tasks.keepAwake", { id: t.id, on: !t.keepAwake })} />
          <button className="ib sm" type="button" aria-label={`Stop ${t.title}`} onClick={() => void c.call("tasks.stop", { id: t.id })}><Icon name="stop" size={13} /></button>
        </>
      )}
      {open && (
        <div role="log" aria-label={`Output of ${t.title}`} className="term" style={{ flexBasis: "100%", maxHeight: 220, overflow: "auto", borderRadius: 10, padding: "8px 12px" }}>
          {t.tail.length ? t.tail.map((l, i) => <div key={i}>{l}</div>) : <span className="dim">no output yet</span>}
        </div>
      )}
    </div>
  );
}

/** Tasks.dc.html: background work for this session, each with its live tail, Stop, and keep-awake. */
export function TasksPane({ sessionId }: { sessionId: string }) {
  const c = useBackend();
  useLiveTasks(c, sessionId);
  const all = useTasks(s => s.byId);
  const tasks = tasksFor(all, sessionId).filter(t => t.kind !== "session");
  // Other sessions held up on Nate (a push to approve, a question) sit here too, with a way to answer.
  const waiting = useSessions(s => s.list).filter(s => s.id !== sessionId && !s.archived && s.status === "waiting");
  const go = useUi(s => s.go);
  const now = tasks.filter(t => t.status !== "scheduled");
  const later = tasks.filter(t => t.status === "scheduled");
  const running = now.filter(t => t.status === "running");
  // The same switch as the Bridge's "Keep this PC awake": the app holds the PC awake while any work runs.
  const [awake, setAwake] = useSetting<boolean>("bridge.keepAwake", true);
  const busy = useSessions(s => s.list.some(x => !x.archived && x.status === "running")) || running.length > 0;

  return (
    <>
      <div className="dock-sub">{running.length} running in the background{waiting.length > 0 && <> &middot; {waiting.length} waiting on you</>}<span className="grow" /><span className="mono">this PC</span></div>
      <div style={{ flex: 1, minHeight: 0, padding: 14, display: "flex", flexDirection: "column", gap: 14, overflow: "auto" }}>
        <div className="list">
          {now.map(t => <TaskRow key={t.id} t={t} />)}
          {waiting.map(s => (
            <div key={s.id} className="li" data-waiting={s.id} style={{ alignItems: "center" }}>
              <span className="ic" style={{ width: 32, height: 32, borderRadius: 9, background: "var(--raised)", display: "grid", placeItems: "center", color: "var(--wait)", flex: "none" }}>
                <Icon name="bell" size={16} />
              </span>
              <div className="t"><div className="row"><span className="dot wait" /><span>{s.title}</span></div><div>{s.detail ?? "waiting on you"}</div></div>
              <button type="button" className="btn sm" onClick={() => go({ view: "session", id: s.id })}>Answer</button>
            </div>
          ))}
        </div>
        {now.length === 0 && waiting.length === 0 && <div className="muted" style={{ fontSize: 12.5 }}>Nothing running.</div>}
        {later.length > 0 && (
          <>
            <div className="label" style={{ marginTop: 4 }}>Scheduled</div>
            <div className="list">{later.map(t => <TaskRow key={t.id} t={t} />)}</div>
          </>
        )}
      </div>
      <div className="dock-foot">
        <div className="row">
          <span className="ic" style={{ color: "var(--acc)" }}><Icon name="coffee" size={18} /></span>
          <div className="col grow"><span style={{ fontSize: 13.5 }}>Keep this PC awake while tasks run</span>
            <span className="muted" style={{ fontSize: 12 }}>{awake ? (busy ? "holding it awake now; the screen may still turn off" : "on; it holds the PC awake when work starts") : "off; the PC may sleep mid-task"}</span></div>
          <button className={awake ? "switch on" : "switch"} type="button" role="switch" aria-checked={awake} aria-label="Keep awake"
            onClick={() => void setAwake(!awake)} />
        </div>
      </div>
    </>
  );
}
