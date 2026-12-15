import { HerzianMark } from "@/lib/mark";
import { useEffect, useLayoutEffect, useRef, type ReactNode } from "react";
import type { Session, Turn } from "@/contract/types";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";
import { answerAsk } from "./answer";
import { AttachmentList } from "./Attachments";
import { ReadAloud } from "@/voice/VoiceButtons";
import { LiveReply, Rich, Thinking, TurnAsk, TurnDecision, TurnLearned, TurnShell, TurnTool } from "./Turns";

type Block = { kind: "user"; turn: Extract<Turn, { kind: "user" }> } | { kind: "alpha"; step: number; turns: Turn[] };

/** Alpha's turns group into one block per step: its words, then its tool cards and decisions. */
export function blocks(turns: Turn[]): Block[] {
  const out: Block[] = [];
  for (const t of turns) {
    if (t.kind === "user") { out.push({ kind: "user", turn: t }); continue; }
    const last = out[out.length - 1];
    const startsBlock = t.kind === "alpha" || t.kind === "ask";
    if (!startsBlock && last && last.kind === "alpha") last.turns.push(t);
    else out.push({ kind: "alpha", step: "step" in t ? t.step : 0, turns: [t] });
  }
  return out;
}

export function Conversation({ session, footer, onScrolled }: { session: Session; footer?: ReactNode; onScrolled?: (down: boolean) => void }) {
  const c = useBackend();
  const go = useUi(s => s.go);
  const ref = useRef<HTMLElement>(null);
  const stuck = useRef(true);
  const id = session.summary.id;
  const record = new Map(session.record.map(r => [r.id, r]));
  const live = useSessions(s => s.live[id]);
  const liveOn = !!live && session.summary.status === "running";

  const fork = async (turnId: string) => {
    const r = await c.call("session.fork", { id, fromTurnId: turnId });
    await useSessions.getState().load(c);
    go({ view: "session", id: r.id });
  };

  // Esc denies the open ask, but only a bare Esc: one that closes a dialog, overlay or bubble panel, or leaves a field,
  // belongs to that, and a deny cannot be taken back.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (e.key !== "Escape" || e.defaultPrevented) return;
      if (document.querySelector(".confirm, [role=dialog], [role=menu], [role=toolbar][aria-label=Screenshot]")) return;
      const ui = useUi.getState();
      if (ui.settingsTab || ui.overlay || ui.panel) return;
      const t = e.target as HTMLElement | null;
      if (t && t !== document.body && (t.matches?.("input, textarea, select, [contenteditable=true]") ?? false)) return;
      const ask = [...session.turns].reverse().find(t => t.kind === "ask" && !t.answered);
      if (ask && ask.kind === "ask") void answerAsk(c, id, ask.askId, "deny").catch(() => {});
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [c, id, session.turns]);

  // Follow new turns unless the person scrolled up to read.
  useLayoutEffect(() => {
    const el = ref.current;
    if (el && stuck.current) el.scrollTop = el.scrollHeight;
  }, [session.turns.length, live?.text.length, live?.thinking.length]);

  const render = (t: Turn): ReactNode => {
    switch (t.kind) {
      case "alpha": return <div key={t.id} className="alpha-say">{t.thinking && <Thinking text={t.thinking} />}{t.text && <Rich text={t.text} />}{t.text && <ReadAloud id={t.id} text={t.text} />}</div>;
      case "tool": return <TurnTool key={t.id} t={t} />;
      case "decision": return <TurnDecision key={t.id} sessionId={id} entry={record.get(t.entry.id) ?? t.entry} />;
      case "ask": return <TurnAsk key={t.id} sessionId={id} t={t} />;
      case "learned": return <TurnLearned key={t.id} t={t} />;
      default: return null;
    }
  };

  return (
    <section className="convo" aria-label="Conversation" ref={ref}
      onScroll={e => { const el = e.currentTarget; stuck.current = el.scrollHeight - el.scrollTop - el.clientHeight < 40; onScrolled?.(el.scrollTop > 24); }}>
      {blocks(session.turns).map((b, i, all) => b.kind === "user" ? (
        <TurnShell key={b.turn.id} className="turn-user" onFork={() => void fork(b.turn.id)}>
          <div className="mu">
            {b.turn.attachments?.length ? <AttachmentList paths={b.turn.attachments} label="Attached" /> : null}
            {b.turn.text}
          </div>
        </TurnShell>
      ) : (
        <TurnShell key={b.turns[0].id} className="turn-alpha" onFork={() => void fork(b.turns[b.turns.length - 1].id)}>
          <div className="ma">
            <span className="av"><HerzianMark size="70%" /></span>
            <div className="mb">
              <div className="who"><b>Alpha</b>step {b.step}</div>
              {b.turns.map(render)}
              {i === all.length - 1 && !liveOn && footer}
            </div>
          </div>
        </TurnShell>
      ))}
      {liveOn && (
        <div className="turn turn-alpha turn-live">
          <div className="ma">
            <span className="av"><HerzianMark size="70%" /></span>
            <div className="mb">
              <div className="who"><b>Alpha</b></div>
              <LiveReply text={live.text} thinking={live.thinking} activity={live.activity} />
              {footer}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}
