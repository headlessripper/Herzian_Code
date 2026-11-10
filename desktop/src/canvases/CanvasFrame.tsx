import type { ReactNode } from "react";
import { Icon } from "@/lib/icons";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";

export type Legend = [style: React.CSSProperties, label: string][];

/** The .g-canvas layout: the canvas top bar (back, title, tabs, legend, live pill), the board, and the inspector. */
export function CanvasFrame<T extends string>({ title, sessionId, tabs, tab, onTab, legend, live, extra, children, inspector }: {
  title: string; sessionId: string; tabs: readonly T[]; tab: T; onTab: (t: T) => void; legend?: Legend; live?: ReactNode; extra?: ReactNode;
  children: ReactNode; inspector: ReactNode;
}) {
  const go = useUi(s => s.go);
  const back = useSessions(s => s.list.find(x => x.id === sessionId)?.title);
  const step = useSessions(s => s.open[sessionId]?.mission.step);
  const folded = useUi(s => s.collapsed.inspector);
  const toggle = useUi(s => s.toggle);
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
          <button type="button" className="ib sm" aria-label={folded ? "Expand inspector" : "Collapse inspector"} title={folded ? "Expand inspector" : "Collapse inspector"}
            onClick={() => toggle("inspector")}><Icon name={folded ? "panelRightOpen" : "panelRightClose"} /></button>
        </header>
        {children}
      </div>
      {!folded && <aside className="insp" aria-label="Inspector">{inspector}</aside>}
    </>
  );
}
