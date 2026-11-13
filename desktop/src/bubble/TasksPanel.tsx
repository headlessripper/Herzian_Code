import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useLiveTasks, useTasks } from "@/store/tasks";
import { Icon } from "@/lib/icons";
import { useUi } from "@/store/ui";
import { PanelFrame } from "./PanelFrame";

/** Bubble.dc.html "Tasks": what runs and what waits on Nate, with Answer jumping to the session. */
export function TasksPanel({ side, top, onClose }: { side: "left" | "right"; top: number; onClose: () => void }) {
  const c = useBackend();
  const go = useUi(s => s.go);
  const list = useSessions(s => s.list);
  const open = useSessions(s => s.open);
  const byId = useTasks(s => s.byId);
  useLiveTasks(c);

  const running = list.filter(s => !s.archived && s.status === "running");
  const waiting = list.filter(s => !s.archived && s.status === "waiting");
  const scheduled = Object.values(byId).filter(t => t.status === "scheduled");
  const background = Object.values(byId).filter(t => t.kind !== "session" && t.status !== "scheduled");
  const title = (sid: string) => list.find(s => s.id === sid)?.title ?? "";
  const jump = (id: string) => { go({ view: "session", id }); onClose(); };

  return (
    <PanelFrame label="Tasks" icon="tasks" color="var(--acc)" side={side} top={top} onClose={onClose}
      meta={`${running.length + background.filter(t => t.status === "running").length} running · ${waiting.length} waiting`}>
      {running.map(s => (
        <button key={s.id} type="button" className="si" onClick={() => jump(s.id)}>
          <span className="dot run" /><span className="n">{s.title}</span>
          <span className="m">{open[s.id] ? `step ${open[s.id].mission.step}` : s.elapsed}</span>
        </button>
      ))}
      {waiting.map(s => (
        <div key={s.id} className="si">
          <span className="dot wait" /><span className="n">{s.title}{s.detail ? <span className="dim"> &middot; {s.detail}</span> : null}</span>
          <button type="button" className="btn pri sm" aria-label={`Answer ${s.title}`} onClick={() => jump(s.id)}>Answer</button>
        </div>
      ))}
      {background.length > 0 && <div className="label" style={{ marginTop: 6 }}>In the background</div>}
      {background.map(t => (
        <div key={t.id} className="si bg-task" data-task={t.id}>
          <span className={`dot ${t.status === "running" ? "run" : t.status === "failed" ? "fail" : "done"}`} />
          <span className="n col" style={{ gap: 2, minWidth: 0 }}>
            <span className="ellipsis">{t.title}</span>
            <span className="dim ellipsis mono" style={{ fontSize: 11 }}>{t.tail.at(-1) || t.detail}{t.sessionId && title(t.sessionId) ? ` · ${title(t.sessionId)}` : ""}</span>
          </span>
          {t.status === "running"
            ? <button type="button" className="ib" aria-label={`Stop ${t.title}`} onClick={() => void c.call("tasks.stop", { id: t.id }).catch(() => {})}><Icon name="stop" size={13} /></button>
            : t.sessionId ? <button type="button" className="ib" aria-label={`Open ${t.title}`} onClick={() => jump(t.sessionId)}><Icon name="right" size={13} /></button> : null}
        </div>
      ))}
      {scheduled.map(t => (
        <div key={t.id} className="si"><span className="dot" /><span className="n">{t.title}</span><span className="m">{t.when ?? "later"}</span></div>
      ))}
      {running.length + waiting.length + scheduled.length + background.length === 0 && <div className="muted" style={{ fontSize: 12.5 }}>Nothing running.</div>}
    </PanelFrame>
  );
}
