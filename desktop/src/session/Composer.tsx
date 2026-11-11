import { useRef, useState, type ReactNode } from "react";
import type { PermissionMode } from "@/contract/types";
import { Icon, type IconName } from "@/lib/icons";
import { isTauri, pickFiles } from "@/native/tauri";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";

export const MODES: [PermissionMode, string, IconName][] = [["plan", "Plan", "eye"], ["default", "Ask first", "shield"], ["accept-edits", "Accept edits", "check"]];

/** The composer. On a session it sends to that session; `variant="new"` is the new-session hero's: its own chips, Start, and `onSubmit` takes the text. */
export function Composer({ sessionId, mode, placeholder = "Answer Alpha, or tell it what to do next", onSubmit, onMode, variant = "session", chips, blocked, blockedAction }: {
  sessionId?: string; mode: PermissionMode; placeholder?: string;
  /** May return a promise: if it rejects, the text comes back and the reason shows. */
  onSubmit?: (text: string, attachments: string[]) => void | Promise<void>; onMode?: (m: PermissionMode) => void;
  variant?: "session" | "new"; chips?: ReactNode;
  /** Why it cannot send yet; disables Start or Send and says so. */
  blocked?: string | null;
  /** A way out of `blocked`, shown beside it. */
  blockedAction?: React.ReactNode;
}) {
  const isNew = variant === "new";
  const c = useBackend();
  const [text, setText] = useState("");
  const attachments = useUi(s => s.attachments);
  const setUi = useUi(s => s.set);
  const box = useRef<HTMLTextAreaElement>(null);
  const [failed, setFailed] = useState<string | null>(null);

  // Clears at once; if the send fails, the text and attachments come back (unless a new message was started) with why.
  const send = () => {
    const t = text.trim();
    if (!t || blocked) return;
    const files = attachments;
    const sent = onSubmit ? onSubmit(t, files) : sessionId ? c.call("session.send", { id: sessionId, text: t, attachments: files }) : undefined;
    setText("");
    setUi({ attachments: [] });
    setFailed(null);
    void Promise.resolve(sent).catch((e: unknown) => {
      setText(cur => cur || text);
      if (!useUi.getState().attachments.length) setUi({ attachments: files });
      setFailed(`Not sent: ${e instanceof Error ? e.message : String(e)}`);
    });
  };

  const setMode = (m: PermissionMode) => {
    if (onMode) return onMode(m);
    if (!sessionId) return;
    void c.call("session.setMode", { id: sessionId, mode: m });
    const s = useSessions.getState().open[sessionId];
    if (s) useSessions.setState({ open: { ...useSessions.getState().open, [sessionId]: { ...s, mode: m } } });
  };

  const attach = async () => {
    const files = await pickFiles();
    if (files.length) setUi({ attachments: [...attachments, ...files] });
  };

  const box_ = (
    <div className="composer">
      {attachments.length > 0 && (
        <div className="row wrap" aria-label="Attachments">
          {attachments.map(a => (
            <span key={a} className="chip sm">
              <Icon name="clip" size={12} />{a.split(/[\\/]/).pop()}
              <button type="button" className="chip-x" aria-label={`Remove ${a}`} onClick={() => setUi({ attachments: attachments.filter(x => x !== a) })}><Icon name="x" size={11} /></button>
            </span>
          ))}
        </div>
      )}
      {failed && <div className="tag r" role="alert">{failed}</div>}
      {blocked && <div className="row muted" style={{ fontSize: 12, gap: 10 }}>{blocked}{blockedAction}</div>}
      <textarea ref={box} aria-label={isNew ? "Objective" : "Message Alpha"} placeholder={placeholder} value={text}
        onChange={e => setText(e.target.value)}
        onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
      <div className={isNew ? "row wrap" : "row"}>
        <button className="ib" type="button" aria-label="Attach" disabled={!isTauri()} title={isTauri() ? "Attach files" : "desktop app only"} onClick={() => void attach()}><Icon name="clip" /></button>
        {!isNew && <button className="ib" type="button" aria-label="Screenshot" onClick={() => setUi({ overlay: "screenshot" })}><Icon name="camera" /></button>}
        {!isNew && <button className="ib" type="button" aria-label="Pick a folder from This PC" onClick={() => setUi({ panel: "pc" })}><Icon name="folder" /></button>}
        {isNew ? chips : MODES.map(([m, label, icon]) => (
          <button key={m} type="button" className={mode === m ? "chip on" : "chip"} aria-pressed={mode === m} onClick={() => setMode(m)}>
            <Icon name={icon} size={14} /> {label}
          </button>
        ))}
        {isNew
          ? <button className="btn pri" type="button" style={{ marginLeft: "auto", height: 38 }} onClick={send} disabled={!text.trim() || !!blocked} title={blocked ?? undefined}>Start <Icon name="upright" /></button>
          : <button className="btn pri" type="button" style={{ marginLeft: "auto" }} onClick={send} disabled={!text.trim()}>Send <Icon name="up" /></button>}
      </div>
    </div>
  );
  return isNew ? box_ : <div className="cwrap">{box_}</div>;
}
