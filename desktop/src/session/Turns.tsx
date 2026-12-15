import { useEffect, useRef, useState, type ReactNode } from "react";
import type { PermissionChoice, RecordEntry, Turn } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { Confirm } from "@/overlays/Confirm";
import { Markdown } from "@/lib/markdown";
import { openUrl } from "@/native/tauri";
import { useBackend } from "@/rpc/BackendProvider";
import { answerAsk } from "./answer";

/** Terminal colour and cursor codes (pytest, npm, git colour their output) stripped for display. */
// eslint-disable-next-line no-control-regex
export const plain = (s: string) => s.replace(/\u001b\[[0-9;?]*[A-Za-z]/g, "");

type ToolTurn = Extract<Turn, { kind: "tool" }>;
type AskTurn = Extract<Turn, { kind: "ask" }>;
type LearnedTurn = Extract<Turn, { kind: "learned" }>;

/** Alpha's text, with `code` spans. */
/** Alpha's words: Markdown (lists, code, links, tables), the way the model wrote them. */
export function Rich({ text }: { text: string }) {
  return <Markdown text={text} className="md md-turn" onLink={u => void openUrl(u)} />;
}

/** What the model thought before it answered: folded by default, one click to read, like other harnesses show it. */
export function Thinking({ text }: { text: string }) {
  const words = text.trim().split(/\s+/).length;
  return (
    <details className="thinking">
      <summary><Icon name="brain" size={13} /> Thought process <span className="dim">· {words.toLocaleString()} words</span></summary>
      <Markdown text={text} className="md thinking-body" />
    </details>
  );
}

/** The reply the model is writing now: its thinking unfolds live (open while it thinks, folded once it answers),
 * then the answer streams in under it. The finished turn replaces this. */
export function LiveReply({ text, thinking, activity }: { text: string; thinking: string; activity?: string }) {
  const answering = text.trim().length > 0;
  const words = thinking.trim() ? thinking.trim().split(/\s+/).length : 0;
  const body = useRef<HTMLDivElement>(null);
  useEffect(() => { const el = body.current; if (el) el.scrollTop = el.scrollHeight; }, [thinking]);
  return (
    <div className="live-reply" aria-live="polite" aria-busy="true">
      {thinking.trim() && (
        <details className="thinking live" open={!answering}>
          <summary>
            <Icon name="brain" size={13} /> {answering ? "Thought process" : <span className="shimmer">{activity && activity !== "Writing the reply" ? activity : "Thinking"}</span>}
            <span className="dim">· {words.toLocaleString()} words</span>
          </summary>
          <div className="thinking-body" ref={body}><Markdown text={thinking} className="md" /></div>
        </details>
      )}
      {answering ? <div className="live-text"><Rich text={text} /><span className="caret" aria-hidden /></div>
        : !thinking.trim() && <div className="live-wait" aria-label={activity || "Working"}><span className="shimmer">{activity || "Getting started"}</span><span className="dots" aria-hidden><i /><i /><i /></span></div>}
    </div>
  );
}

const secs = (ms: number) => (ms < 1000 ? `${Math.max(1, Math.round(ms))} ms` : `${(ms / 1000).toFixed(1)} s`);

export function TurnTool({ t }: { t: ToolTurn }) {
  return (
    <div className={t.surprise ? "tool surprise" : "tool"}>
      <div className="h">
        <span className="ic" style={t.surprise ? { color: "var(--acc)" } : undefined}><Icon name={t.surprise ? "alert" : t.tool === "edit" ? "file" : "terminal"} size={15} /></span>
        <span className="nm">{t.tool}</span>
        <span className="arg">{t.target}</span>
        {t.surprise ? (
          <><span className="tag v"><Icon name="zap" size={11} /> Surprise</span><span className="bad"><Icon name="x" /></span></>
        ) : (
          <><span className="mono dim" style={{ fontSize: 11 }}>{secs(t.ms)}</span><span className="ok"><Icon name="check" /></span></>
        )}
      </div>
      <dl>
        {t.expected && <><dt>Expected</dt><dd>{t.expected}</dd></>}
        <dt>Got</dt><dd className="tool-out">{plain(t.got) || <span className="dim">(no output)</span>}</dd>
        {t.replanned && <><dt>Replanned</dt><dd className="hi">{t.replanned}</dd></>}
      </dl>
    </div>
  );
}

export function TurnLearned({ t }: { t: LearnedTurn }) {
  return (
    <div className="tool">
      <div className="h">
        <span className="ic" style={{ color: "var(--mind)" }}><Icon name="brain" size={15} /></span>
        <span className="nm">learned</span><span className="arg">{t.entry.kind}</span><span className="tag c">kept</span>
      </div>
      <dl><dt>Next time</dt><dd className="hi">{t.entry.text}</dd><dt>From</dt><dd>{t.from}</dd></dl>
    </div>
  );
}

export function TurnDecision({ sessionId, entry }: { sessionId: string; entry: RecordEntry }) {
  const c = useBackend();
  const [overruling, setOverruling] = useState(false);
  const [text, setText] = useState("");
  const pin = () => void c.call("decision.pin", { sessionId, entryId: entry.id, pinned: !entry.pinned });
  const save = async () => {
    if (!text.trim()) return;
    await c.call("decision.overrule", { sessionId, entryId: entry.id, constraint: text.trim() });
    setOverruling(false);
    setText("");
  };
  return (
    <>
      <div className={entry.status === "contradicted" ? "decision overruled" : "decision"}>
        <Icon name="pin" size={15} />
        <span><b>Decision</b> {entry.text}</span>
        <button type="button" onClick={pin}>{entry.pinned ? "Pinned" : "Pin"}</button>
        <button type="button" onClick={() => setOverruling(o => !o)}>Overrule</button>
      </div>
      {overruling && (
        <form className="row overrule" onSubmit={e => { e.preventDefault(); void save(); }}>
          <input className="field" style={{ flex: 1 }} aria-label="Make this a constraint" placeholder="Make this a constraint"
            value={text} onChange={e => setText(e.target.value)} autoFocus />
          <button type="submit" className="btn sm pri">Save constraint</button>
        </form>
      )}
    </>
  );
}

const ANSWER: Record<PermissionChoice, string> = { once: "Allowed once", always: "Always allowed", deny: "Denied" };

export function TurnAsk({ sessionId, t }: { sessionId: string; t: AskTurn }) {
  const c = useBackend();
  const [sent, setSent] = useState<PermissionChoice | null>(null);
  const [confirmAlways, setConfirmAlways] = useState(false);
  const answer = (choice: PermissionChoice) => {
    if (sent || t.answered) return;
    setSent(choice);
    answerAsk(c, sessionId, t.askId, choice).catch(() => setSent(null));
  };
  const done = t.answered ?? sent;
  return (
    <div className="ask" role="alertdialog" aria-label="Permission needed">
      <div className="row">
        <span className={done ? "dot done" : "dot wait"} />
        <b style={{ fontWeight: 600 }}>{t.title}</b>
        <span className="tag a" style={{ marginLeft: "auto" }}>{t.reason}</span>
      </div>
      <pre>{t.command}</pre>
      <div className="muted" style={{ fontSize: 12.5 }}>{t.why}</div>
      {done ? (
        <div className="row"><span className={done === "deny" ? "tag r" : "tag l"}>{ANSWER[done]}</span></div>
      ) : (
        <div className="row">
          <button className="btn pri sm" type="button" onClick={() => answer("once")}>Allow once</button>
          <button className="btn sm" type="button" onClick={() => setConfirmAlways(true)}>Always allow {t.always}</button>
          <button className="btn sm ghost" type="button" onClick={() => answer("deny")}>Deny</button>
          <span className="mono dim" style={{ fontSize: 11, marginLeft: "auto" }}>Esc to deny</span>
        </div>
      )}
      {confirmAlways && (
        <Confirm title={`Always allow ${t.always}?`} confirmLabel="Always allow"
          body={<>Alpha will run <span className="mono">{t.always}</span> commands in this project without asking. You can take this back in Settings, Code.</>}
          onCancel={() => setConfirmAlways(false)}
          onConfirm={() => { setConfirmAlways(false); answer("always"); }} />
      )}
    </div>
  );
}

/** One turn with its hover menu (fork from here). */
export function TurnShell({ onFork, children, className }: { onFork: () => void; children: ReactNode; className: string }) {
  return (
    <div className={`turn ${className}`}>
      {children}
      <button type="button" className="ib sm turn-fork" aria-label="Fork from here" title="Fork from here" onClick={onFork}><Icon name="branch" size={13} /></button>
    </div>
  );
}
