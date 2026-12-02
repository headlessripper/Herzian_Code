import { usePersisted } from "@/lib/persist";
import { useEffect, useRef, useState, type ReactNode } from "react";
import type { PermissionMode } from "@/contract/types";
import { Icon, type IconName } from "@/lib/icons";
import { isTauri, onFileDrop, pickFiles } from "@/native/tauri";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";
import { AttachmentList, readFile, rememberAttachment } from "./Attachments";
import { ContextMeter } from "./ContextMeter";

export const MODES: [PermissionMode, string, IconName][] = [["plan", "Plan", "eye"], ["default", "Ask first", "shield"], ["accept-edits", "Accept edits", "check"], ["auto", "Auto", "sparkles"]];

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
  const [text, setText] = usePersisted(`draft:${sessionId ?? "new"}`, "");
  const attachments = useUi(s => s.attachments);
  const setUi = useUi(s => s.set);
  const box = useRef<HTMLTextAreaElement>(null);
  const [failed, setFailed] = useState<string | null>(null);
  const [uploading, setUploading] = useState(0);
  const [over, setOver] = useState(false);
  const fileInput = useRef<HTMLInputElement>(null);
  const add = (paths: string[]) => {
    const cur = useUi.getState().attachments;
    const next = [...cur, ...paths.filter(p => !cur.includes(p))];
    if (next.length !== cur.length) setUi({ attachments: next });
  };
  // Files from the browser (the file input, a paste, a drop): saved by the backend where Alpha can read them.
  const upload = async (files: File[]) => {
    if (!files.length) return;
    setUploading(n => n + files.length);
    setFailed(null);
    for (const f of files) {
      try {
        const name = f.name && f.name !== "image.png" ? f.name : `pasted-${new Date().toISOString().replace(/[:.]/g, "-")}.${(f.type.split("/")[1] || "png").replace("jpeg", "jpg")}`;
        const info = await c.call("attachments.put", { name, data: await readFile(f) });
        rememberAttachment(info);
        add([info.path]);
      } catch (e) {
        setFailed(`Could not attach ${f.name || "the file"}: ${e instanceof Error ? e.message : String(e)}`);
      } finally {
        setUploading(n => n - 1);
      }
    }
  };
  // In the desktop app a drop on the window hands paths (the file stays where it is; Alpha reads it there).
  useEffect(() => {
    let off: (() => void) | undefined, live = true;
    void onFileDrop(e => {
      if (e.type === "over") setOver(true);
      else if (e.type === "leave") setOver(false);
      else { setOver(false); add(e.paths); }
    }).then(u => { if (live) off = u; else u(); });
    return () => { live = false; off?.(); };
  }, []);   // eslint-disable-line react-hooks/exhaustive-deps

  // Clears at once; if the send fails, the text and attachments come back (unless a new message was started) with why.
  const send = () => {
    const t = text.trim();
    if ((!t && (isNew || !attachments.length)) || blocked || uploading) return;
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
    if (!isTauri()) { fileInput.current?.click(); return; }
    add(await pickFiles());
  };

  const box_ = (
    <div className={`composer${over ? " drop-over" : ""}`}
      onDragOver={e => { if (e.dataTransfer.types.includes("Files")) { e.preventDefault(); setOver(true); } }}
      onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget as Node)) setOver(false); }}
      onDrop={e => { if (e.dataTransfer.files.length) { e.preventDefault(); setOver(false); void upload(Array.from(e.dataTransfer.files)); } }}>
      {over && <div className="drop-hint" aria-hidden><Icon name="clip" size={18} /> Drop files, images or folders for Alpha to look at</div>}
      <AttachmentList paths={attachments} onRemove={p => setUi({ attachments: useUi.getState().attachments.filter(x => x !== p) })} />
      {uploading > 0 && <div className="muted" role="status" style={{ fontSize: 12 }}>Attaching {uploading} {uploading === 1 ? "file" : "files"}…</div>}
      <input ref={fileInput} type="file" multiple hidden aria-label="Choose files to attach"
        onChange={e => { const f = Array.from(e.currentTarget.files ?? []); e.currentTarget.value = ""; void upload(f); }} />
      {failed && <div className="tag r" role="alert">{failed}</div>}
      {blocked && <div className="row muted" style={{ fontSize: 12, gap: 10 }}>{blocked}{blockedAction}</div>}
      <textarea ref={box} aria-label={isNew ? "Objective" : "Message Alpha"} placeholder={placeholder} value={text}
        onChange={e => setText(e.target.value)}
        onPaste={e => { const f = Array.from(e.clipboardData.files); if (f.length) { e.preventDefault(); void upload(f); } }}
        onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
      <div className={isNew ? "row wrap" : "row"}>
        <button className="ib" type="button" aria-label="Attach" title="Attach files, images or documents (or paste and drop them)" onClick={() => void attach()}><Icon name="clip" /></button>
        {!isNew && <button className="ib" type="button" aria-label="Screenshot" title="Screenshot a screen, window or region" onClick={() => setUi({ overlay: "screenshot" })}><Icon name="scan" /></button>}
        <button className="ib" type="button" aria-label="Take a photo" title="Take a photo with the camera" onClick={() => setUi({ overlay: "camera", shotAsk: null })}><Icon name="webcam" /></button>
        {!isNew && <button className="ib" type="button" aria-label="Pick a folder from This PC" onClick={() => setUi({ panel: "pc" })}><Icon name="folder" /></button>}
        {isNew ? chips : MODES.map(([m, label, icon]) => (
          <button key={m} type="button" className={mode === m ? "chip on" : "chip"} aria-pressed={mode === m} onClick={() => setMode(m)}>
            <Icon name={icon} size={14} /> {label}
          </button>
        ))}
        {isNew
          ? <button className="btn pri" type="button" style={{ marginLeft: "auto", height: 38 }} onClick={send} disabled={!text.trim() || !!blocked || uploading > 0} title={blocked ?? undefined}>Start <Icon name="upright" /></button>
          : <><span style={{ marginLeft: "auto" }} />{sessionId && <ContextMeter sessionId={sessionId} />}<button className="btn pri" type="button" onClick={send} disabled={(!text.trim() && !attachments.length) || uploading > 0}>Send <Icon name="up" /></button></>}
      </div>
    </div>
  );
  return isNew ? box_ : <div className="cwrap">{box_}</div>;
}
