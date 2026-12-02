import { HerzianMark } from "@/lib/mark";
import { useEffect, useRef, useState } from "react";
import type { SideMessage } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { Rich } from "@/session/Turns";

/** SideChat.dc.html: the same mind on a separate thread. It never sends to the job; "Add to mission" is the one way across. */
export function SideChatPane({ sessionId }: { sessionId: string }) {
  const c = useBackend();
  const [msgs, setMsgs] = useState<SideMessage[]>([]);
  const [from, setFrom] = useState(0);
  const [text, setText] = useState("");
  const [added, setAdded] = useState<Set<number>>(new Set());
  const end = useRef<HTMLDivElement>(null);

  useEffect(() => {
    let live = true;
    void c.call("sidechat.history", { sessionId }).then(h => { if (live) setMsgs(h); }).catch(() => {});
    const off = c.onEvent(e => { if (e.type === "sidechat" && e.sessionId === sessionId) setMsgs(m => [...m, e.message]); });
    return () => { live = false; off(); };
  }, [c, sessionId]);

  useEffect(() => { end.current?.scrollIntoView?.({ block: "end" }); }, [msgs.length]);

  const send = () => {
    const t = text.trim();
    if (!t) return;
    setText("");
    void c.call("sidechat.send", { sessionId, text: t });
  };
  const toMission = async (i: number, m: SideMessage) => {
    await c.call("sidechat.toSession", { sessionId, text: m.text });
    setAdded(s => new Set(s).add(i));
  };

  return (
    <>
      <div className="dock-sub"><Icon name="chat" size={14} /> Doesn't change the mission or touch files<span className="grow" />
        <button className="btn sm ghost" type="button" onClick={() => setFrom(msgs.length)}>Clear</button></div>
      <div style={{ flex: 1, minHeight: 0, padding: 16, display: "flex", flexDirection: "column", gap: 16, overflow: "auto" }}>
        {msgs.map((m, i) => i < from ? null : m.role === "user" ? (
          <div key={i} className="mu" style={{ maxWidth: "88%" }}>{m.text}</div>
        ) : (
          <div key={i} className="ma">
            <span className="av" style={{ width: 24, height: 24, fontSize: 16 }}><HerzianMark size="70%" /></span>
            <div className="mb" style={{ fontSize: 13.5 }}>
              <div><Rich text={m.text} /></div>
              {m.from && <div className="muted" style={{ fontSize: 12.5 }}>From: {m.from}</div>}
              <div className="row">
                {added.has(i)
                  ? <span className="tag l">added to the mission</span>
                  : <button className="btn sm" type="button" onClick={() => void toMission(i, m)}><Icon name="plus" size={14} /> Add to mission as a constraint</button>}
              </div>
            </div>
          </div>
        ))}
        <div ref={end} />
      </div>
      <div style={{ padding: "12px 14px 14px", borderTop: "1px solid var(--line)" }}>
        <div className="composer" style={{ padding: 10, gap: 8, borderRadius: 14 }}>
          <textarea aria-label="Side chat" placeholder="Ask on the side" style={{ height: 22, fontSize: 14 }} value={text}
            onChange={e => setText(e.target.value)} onKeyDown={e => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); send(); } }} />
          <div className="row"><span className="mono dim" style={{ fontSize: 11 }}>same mind, separate thread</span>
            <button className="btn pri sm" type="button" aria-label="Send on the side" style={{ marginLeft: "auto" }} disabled={!text.trim()} onClick={send}><Icon name="up" size={15} /></button></div>
        </div>
      </div>
    </>
  );
}
