import { useState, type ReactNode } from "react";
import type { PermissionChoice, RecordEntry, Turn } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { answerAsk } from "./answer";

/** Terminal colour and cursor codes (pytest, npm, git colour their output) stripped for display. */
// eslint-disable-next-line no-control-regex
export const plain = (s: string) => s.replace(/\u001b\[[0-9;?]*[A-Za-z]/g, "");

type ToolTurn = Extract<Turn, { kind: "tool" }>;
type AskTurn = Extract<Turn, { kind: "ask" }>;
type LearnedTurn = Extract<Turn, { kind: "learned" }>;

/** Alpha's text, with `code` spans. */
export function Rich({ text }: { text: string }) {
  const parts = text.split("`");
  return <>{parts.map((p, i) => (i % 2 ? <code key={i}>{p}</code> : <span key={i}>{p}</span>))}</>;
}

const secs = (ms: number) => `${(ms / 1000).toFixed(1)} s`;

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
        <dt>Expected</dt><dd>{t.expected}</dd>
        <dt>Got</dt><dd>{plain(t.got)}</dd>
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
