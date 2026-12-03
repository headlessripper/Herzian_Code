import type { PermissionMode, Session, SessionStyle } from "@/contract/types";
import { isWork } from "@/session/style";
import { ModeMenu } from "@/session/ModeMenu";
import { useSessions } from "@/store/sessions";
import { Icon } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { canLand, testsRed } from "@/session/landing";
import { useUi } from "@/store/ui";
import { Bell } from "./Bell";
import { Feeling } from "./Feeling";
import { ExpandSessions } from "./Sidebar";

export const MODE_LABEL: Record<PermissionMode, string> = { plan: "Plan", default: "Ask first", "accept-edits": "Accept edits", auto: "Auto", bypass: "Bypass" };

/** The session top bar: crumb, mode, cortex, spend, and pause (or put on the ground when done). */
export function TopBar({ session, onLand }: { session: Session; onLand?: () => void }) {
  const c = useBackend();
  const setUi = useUi(s => s.set);
  const m = session.mission;
  const done = session.summary.status === "review" || session.summary.status === "done";
  // Idle after a reply just waits for the next message; only a run that was stopped part-way offers Resume.
  const paused = session.summary.status === "idle" && /^paused/i.test(session.summary.detail ?? "");
  const running = session.summary.status === "running";
  return (
    <header className="top">
      <ExpandSessions />
      <div className="crumb">
        <b>{session.summary.title}</b>
        <span className="mono"><Icon name="branch" size={13} style={{ display: "inline", verticalAlign: -2 }} /> {session.branch}</span>
      </div>
      <div className="grow" />
      <StyleSwitch session={session} />
      <ModeMenu mode={session.mode} className="pill" onPick={m => {
        void c.call("session.setMode", { id: session.summary.id, mode: m });
        const o = useSessions.getState().open[session.summary.id];
        if (o) useSessions.setState({ open: { ...useSessions.getState().open, [session.summary.id]: { ...o, mode: m } } });
      }} />
      <button type="button" className="pill cortex-pill" aria-label="Switch cortex" title={`Thinking with ${m.cortex?.label ?? "no cortex yet"}. Click to switch.`} onClick={() => setUi({ overlay: "cortex" })}>
        <span className="c"><Icon name="zap" size={15} /></span><span className="lbl ellipsis">{m.cortex?.label ?? "Pick a cortex"}</span><span className="dim">{m.cortex?.where}</span>
        <Icon name="down" size={14} style={{ color: "var(--text-3)" }} />
      </button>
      {isWork(session) && <span className="pill mono spend" style={{ fontSize: 12 }}>${m.costUsd.toFixed(2)} &middot; {m.minutes}/{m.maxMinutes} min</span>}
      <Feeling sessionId={session.summary.id} />
      <Bell />
      {done && canLand(session) ? (
        <button type="button" className="btn pri" onClick={onLand}><Icon name="check" /> Put on the ground</button>
      ) : done && testsRed(session) ? (
        <span className="tag" role="status" title="Alpha's checks failed on the last run">Tests are failing</span>
      ) : paused ? (
        <button type="button" className="btn" onClick={() => void c.call("session.resume", { id: session.summary.id })}><Icon name="refresh" size={15} /> Resume</button>
      ) : running ? (
        <button type="button" className="btn" onClick={() => void c.call("session.pause", { id: session.summary.id })}><Icon name="pause" size={15} /> Pause</button>
      ) : null}
    </header>
  );
}

const STYLES: [SessionStyle, string][] = [["auto", "Auto"], ["chat", "Chat"], ["work", "Work"]];

/** Chat, Work, or Auto: Auto lets the router decide per message, and shows what it decided. */
export function StyleSwitch({ session }: { session: Session }) {
  const c = useBackend();
  const id = session.summary.id;
  const style = session.style ?? "auto";
  const now = isWork(session) ? "Work" : "Chat";
  const pick = (v: SessionStyle) => {
    void c.call("session.setStyle", { id, style: v });
    const o = useSessions.getState().open[id];
    if (o) useSessions.setState({ open: { ...useSessions.getState().open, [id]: { ...o, style: v } } });
  };
  return (
    <div className="seg" role="radiogroup" aria-label="Chat or work" title={style === "auto" ? `Auto: Herzian reads each message (now ${now})` : undefined}>
      {STYLES.map(([v, label]) => (
        <button key={v} type="button" role="radio" aria-checked={style === v} aria-label={label} title={label} className={style === v ? "on" : ""} onClick={() => pick(v)}>
          <Icon name={v === "chat" ? "chat" : v === "work" ? "hammer" : "sparkles"} size={13} />
          <span className="lbl">{v === "auto" && style === "auto" ? `Auto · ${now}` : label}</span>
        </button>
      ))}
    </div>
  );
}
