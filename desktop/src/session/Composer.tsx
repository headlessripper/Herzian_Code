import { usePersisted } from "@/lib/persist";
import { useEffect, useLayoutEffect, useRef, useState, type ReactNode } from "react";
import type { PermissionMode } from "@/contract/types";
import { Icon, type IconName } from "@/lib/icons";
import { isTauri, onFileDrop, pickFiles } from "@/native/tauri";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";
import { AttachmentList, readFile, rememberAttachment } from "./Attachments";
import { ContextMeter } from "./ContextMeter";

import { ModeMenu } from "./ModeMenu";
import { ThinkChip } from "./ThinkChip";
import { AddMenu } from "./AddMenu";
import { MicButton, VoiceModeButton } from "@/voice/VoiceButtons";
export const MODES: [PermissionMode, string, IconName][] = [["plan", "Plan", "eye"], ["default", "Ask first", "shield"], ["accept-edits", "Accept edits", "check"], ["auto", "Auto", "sparkles"]];

/** The composer. On a session it sends to that session; `variant="new"` is the new-session hero's: its own chips, Start, and `onSubmit` takes the text. */
/** A send error in words a person can act on, not the backend's raw message. */
export function friendly(e: unknown): string {
  const m = (e instanceof Error ? e.message : String(e ?? "")).replace(/^(Not sent:\s*|Error:\s*)/i, "").trim();
  if (/websocket|not connected|connection (closed|lost)|ECONNREFUSED|failed to fetch/i.test(m))
    return "Herzian Code's backend is not reachable right now. It reconnects on its own; try again in a moment.";
  if (/no cortex|no model|cortex is not reachable|llama-server|connection refused.*80\d\d/i.test(m))
    return "No model is answering. Load one in Models (or pick another model at the top), then send again.";
  if (/timed? ?out/i.test(m)) return "The model took too long to answer. Try again, or pick a faster model.";
  const notFolder = /^(.+?) is not a folder$/.exec(m);
  if (notFolder) {
    const name = notFolder[1].split(/[\\/]/).filter(Boolean).pop() ?? notFolder[1];
    return `The folder “${name}” could not be found. It may have been moved or renamed: pick it again, or choose “No folder” to just chat.`;
  }
  return m || "Something went wrong.";
}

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
  // The box grows with what is typed or pasted, up to a limit, then scrolls.
  useLayoutEffect(() => {
    const el = box.current;
    if (!el) return;
    const max = Math.max(120, Math.min(isNew ? 420 : 360, Math.round(window.innerHeight * (isNew ? 0.45 : 0.4))));
    el.style.height = "auto";
    const h = Math.min(el.scrollHeight, max);
    el.style.height = `${Math.max(24, h)}px`;
    el.style.overflowY = el.scrollHeight > max ? "auto" : "hidden";
  }, [text, isNew]);
  // An image is attached: the vision helper is about to be needed, so the GPU broker may bring it up now.
  const hasImage = attachments.some(p => /\.(png|jpe?g|gif|webp|bmp)$/i.test(p));
  useEffect(() => { if (hasImage) void c.call("gpu.hint", { helper: "vision" }).catch(() => {}); }, [c, hasImage]);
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
      setFailed(friendly(e));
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
      {failed && (
        <div className="send-error" role="alert" style={{ display: "flex", gap: 10, alignItems: "flex-start", padding: "8px 12px", borderRadius: 10,
          background: "color-mix(in srgb, var(--red, #e5484d) 12%, transparent)", border: "1px solid color-mix(in srgb, var(--red, #e5484d) 35%, transparent)", fontSize: 13 }}>
          <Icon name="alert" size={15} style={{ marginTop: 2, flex: "none" }} />
          <span className="col grow" style={{ gap: 2 }}><b>Your message was not sent</b><span style={{ whiteSpace: "normal" }}>{failed}</span>
            <span className="muted" style={{ fontSize: 12 }}>Your text is back in the box: fix this and press Send again.</span></span>
          <button type="button" className="ib sm" aria-label="Dismiss" onClick={() => setFailed(null)}><Icon name="x" size={13} /></button>
        </div>
      )}
      {blocked && <div className="row muted" style={{ fontSize: 12, gap: 10 }}>{blocked}{blockedAction}</div>}
      <textarea ref={box} aria-label={isNew ? "Objective" : "Message Alpha"} placeholder={placeholder} value={text}
        onChange={e => setText(e.target.value)}
        onPaste={e => { const f = Array.from(e.clipboardData.files); if (f.length) { e.preventDefault(); void upload(f); } }}
        onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
      <div className={isNew ? "row wrap" : "row"}>
        <AddMenu count={attachments.length} items={[
          { label: "Attach", icon: "clip", hint: "Files, images or documents", run: () => void attach() },
          ...(!isNew ? [{ label: "Screenshot", icon: "scan" as const, hint: "A screen, a window or a region", run: () => setUi({ overlay: "screenshot" }) }] : []),
          { label: "Take a photo", icon: "webcam", hint: "With the camera", run: () => setUi({ overlay: "camera", shotAsk: null }) },
          ...(!isNew ? [{ label: "Pick a folder from This PC", icon: "folder" as const, hint: "Point Alpha at a folder", run: () => setUi({ panel: "pc" }) }] : []),
        ]} />
        {isNew ? chips : <ModeMenu mode={mode} onPick={setMode} />}
        <ThinkChip />
        <MicButton onText={t => setText(cur => (cur.trim() ? cur.replace(/\s*$/, " ") : "") + t)} />
        {!isNew && sessionId && <VoiceModeButton />}
        {isNew
          ? <button className="btn pri" type="button" style={{ marginLeft: "auto", height: 38 }} onClick={send} disabled={!text.trim() || !!blocked || uploading > 0} title={blocked ?? undefined}>Start <Icon name="upright" /></button>
          : <><span style={{ marginLeft: "auto" }} />{sessionId && <ContextMeter sessionId={sessionId} />}<button className="btn pri" type="button" onClick={send} disabled={(!text.trim() && !attachments.length) || uploading > 0}>Send <Icon name="up" /></button></>}
      </div>
    </div>
  );
  return isNew ? box_ : <div className="cwrap">{box_}</div>;
}
