import { useEffect, useRef, useState, type ReactNode } from "react";
import { EdgeGrip } from "@/shell/EdgeGrip";
import { Icon } from "@/lib/icons";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";

export type Legend = [style: React.CSSProperties, label: string][];

/** The .g-canvas layout: the canvas top bar (back, title, tabs, legend, live pill), the board, and the inspector. */
export function CanvasFrame<T extends string>({ title, sessionId, tabs, tab, onTab, legend, live, extra, children, inspector, selection }: {
  title: string; sessionId: string; tabs: readonly T[]; tab: T; onTab: (t: T) => void; legend?: Legend; live?: ReactNode; extra?: ReactNode;
  children: ReactNode; inspector: ReactNode;
  /** What is selected on the board. Picking something while the inspector is folded opens it until Esc. */
  selection?: string | null;
}) {
  const go = useUi(s => s.go);
  const back = useSessions(s => s.list.find(x => x.id === sessionId)?.title);
  const step = useSessions(s => s.open[sessionId]?.mission.step);
  const folded = useUi(s => s.collapsed.inspector);
  const toggle = useUi(s => s.toggle);
  const [peek, setPeek] = useState(false);
  const last = useRef(selection);
  useEffect(() => {
    if (selection && selection !== last.current && folded) setPeek(true);
    last.current = selection;
  }, [selection, folded]);
  useEffect(() => {
    if (!peek) return;
    const esc = (e: KeyboardEvent) => {
      const typing = e.target instanceof Element && e.target.closest("input,textarea,select");
      if (e.key === "Escape" && !useUi.getState().modals && !typing) setPeek(false);
    };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [peek]);
  const open = !folded || peek;
  const flip = () => { if (peek) { setPeek(false); toggle("inspector", true); } else toggle("inspector"); };
  return (
    <>
      <div className="col" style={{ height: "100%", minWidth: 0 }}>
        <header className="top">
          {back && (
            <button type="button" className="btn sm ghost" onClick={() => go({ view: "session", id: sessionId })} style={{ maxWidth: 220 }}>
              <Icon name="left" size={15} /><span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{back}</span>
            </button>
          )}
          <b style={{ fontSize: 17, fontWeight: 600 }}>{title}</b>
          <nav className="seg" aria-label="View">
            {tabs.map(t => <button key={t} type="button" className={t === tab ? "on" : ""} aria-pressed={t === tab} onClick={() => onTab(t)}>{t}</button>)}
          </nav>
          {extra}
          <div className="grow" />
          {legend && <div className="legend">{legend.map(([st, l]) => <span key={l}><i style={st} />{l}</span>)}</div>}
          {live ?? (step != null && <span className="pill" style={{ fontSize: 12.5 }}><span className="dot run" />Live &middot; step {step}</span>)}
          <button type="button" className="ib sm" aria-label={open ? "Collapse inspector" : "Expand inspector"} title={open ? "Collapse inspector (Ctrl Shift B)" : "Expand inspector (Ctrl Shift B)"}
            onClick={flip}><Icon name={open ? "panelRightClose" : "panelRightOpen"} /></button>
        </header>
        {children}
      </div>
      {open && (
        // Docked as a column on a wide window; over the board (an overlay) when peeked or when the window is narrow.
        <aside className={peek ? "insp peek" : "insp"} aria-label="Inspector">
          <EdgeGrip panel="inspector" edge="left" />
          <button type="button" className="ib sm insp-close" aria-label="Close details"
            onClick={() => (peek ? setPeek(false) : toggle("inspector", true))}><Icon name="x" size={15} /></button>
          {inspector}
        </aside>
      )}
    </>
  );
}
