import type { PermissionMode, Session } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { canLand, testsRed } from "@/session/landing";
import { useUi } from "@/store/ui";
import { Bell } from "./Bell";
import { Feeling } from "./Feeling";

export const MODE_LABEL: Record<PermissionMode, string> = { plan: "Plan", default: "Ask first", "accept-edits": "Accept edits", bypass: "Bypass" };

/** The session top bar: crumb, mode, cortex, spend, and pause (or put on the ground when done). */
export function TopBar({ session, onLand }: { session: Session; onLand?: () => void }) {
  const c = useBackend();
  const setUi = useUi(s => s.set);
  const m = session.mission;
  const done = session.summary.status === "review" || session.summary.status === "done";
  const paused = session.summary.status === "idle";
  return (
    <header className="top">
      <div className="crumb">
        <b>{session.summary.title}</b>
        <span className="mono"><Icon name="branch" size={13} style={{ display: "inline", verticalAlign: -2 }} /> {session.branch}</span>
      </div>
      <div className="grow" />
      <span className="pill" aria-label="Permission mode"><Icon name="shield" size={15} style={{ color: "var(--acc)" }} /> {MODE_LABEL[session.mode]} <Icon name="down" size={14} style={{ color: "var(--text-3)" }} /></span>
      <button type="button" className="pill" aria-label="Switch cortex" onClick={() => setUi({ overlay: "cortex" })}>
        <span className="c"><Icon name="zap" size={15} /></span>{m.cortex.label}<span className="dim">{m.cortex.where}</span>
        <Icon name="down" size={14} style={{ color: "var(--text-3)" }} />
      </button>
      <span className="pill mono" style={{ fontSize: 12 }}>${m.costUsd.toFixed(2)} &middot; {m.minutes}/{m.maxMinutes} min</span>
      <Feeling sessionId={session.summary.id} />
      <Bell />
      {done && canLand(session) ? (
        <button type="button" className="btn pri" onClick={onLand}><Icon name="check" /> Put on the ground</button>
      ) : done && testsRed(session) ? (
        <span className="tag" role="status" title="Alpha's checks failed on the last run">Tests are failing</span>
      ) : paused ? (
        <button type="button" className="btn" onClick={() => void c.call("session.resume", { id: session.summary.id })}><Icon name="refresh" size={15} /> Resume</button>
      ) : (
        <button type="button" className="btn" onClick={() => void c.call("session.pause", { id: session.summary.id })}><Icon name="pause" size={15} /> Pause</button>
      )}
    </header>
  );
}
