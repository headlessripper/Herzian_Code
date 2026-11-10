import { useEffect } from "react";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useTasks } from "@/store/tasks";
import { useUi } from "@/store/ui";
import { PanelFrame } from "./PanelFrame";

/** Bubble.dc.html "Tasks": what runs and what waits on Nate, with Answer jumping to the session. */
export function TasksPanel({ side, top, onClose }: { side: "left" | "right"; top: number; onClose: () => void }) {
  const c = useBackend();
  const go = useUi(s => s.go);
  const list = useSessions(s => s.list);
  const open = useSessions(s => s.open);
  const byId = useTasks(s => s.byId);
  const load = useTasks(s => s.load);
  useEffect(() => { void load(c).catch(() => {}); }, [c, load]);

  const running = list.filter(s => !s.archived && s.status === "running");
  const waiting = list.filter(s => !s.archived && s.status === "waiting");
  const scheduled = Object.values(byId).filter(t => t.status === "scheduled");
  const jump = (id: string) => { go({ view: "session", id }); onClose(); };

  return (
    <PanelFrame label="Tasks" icon="tasks" color="var(--acc)" side={side} top={top} onClose={onClose}
      meta={`${running.length} running · ${waiting.length} waiting`}>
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
      {scheduled.map(t => (
        <div key={t.id} className="si"><span className="dot" /><span className="n">{t.title}</span><span className="m">{t.when ?? "later"}</span></div>
      ))}
      {running.length + waiting.length + scheduled.length === 0 && <div className="muted" style={{ fontSize: 12.5 }}>Nothing running.</div>}
    </PanelFrame>
  );
}
