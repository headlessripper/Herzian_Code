import { useEffect, useState } from "react";
import { EdgeGrip } from "@/shell/EdgeGrip";
import { Icon, type IconName } from "@/lib/icons";
import { openPaneWindow, openWebWindow } from "@/native/windows";
import { useSessions } from "@/store/sessions";
import { useBackend } from "@/rpc/BackendProvider";
import { tasksFor, useTasks } from "@/store/tasks";
import { PANES, type PaneId, useUi } from "@/store/ui";
import { BrowserPane } from "./BrowserPane";
import { ChangesPane } from "./ChangesPane";
import { FilesPane } from "./FilesPane";
import { SideChatPane } from "./SideChatPane";
import { TasksPane } from "./TasksPane";
import { TerminalPane } from "./TerminalPane";

export const PANE_META: Record<PaneId, [string, IconName]> = {
  terminal: ["Terminal", "terminal"], changes: ["Changes", "diff"], browser: ["Browser", "globe"],
  files: ["Files", "folder"], tasks: ["Tasks", "tasks"], sidechat: ["Side chat", "chat"],
};

/** One pane's body, wrapped as a labelled region. */
export function Pane({ pane, sessionId }: { pane: PaneId; sessionId: string }) {
  const [label] = PANE_META[pane];
  const body = pane === "changes" ? <ChangesPane sessionId={sessionId} />
    : pane === "tasks" ? <TasksPane sessionId={sessionId} />
    : pane === "sidechat" ? <SideChatPane sessionId={sessionId} />
    : pane === "files" ? <FilesPane sessionId={sessionId} />
    : pane === "terminal" ? <TerminalPane sessionId={sessionId} />
    : pane === "browser" ? <BrowserPane sessionId={sessionId} />
    : <div className="placeholder">{label}</div>;
  return <section className="col pane" aria-label={`${label} pane`} style={{ flex: 1, minHeight: 0 }}>{body}</section>;
}

/** The dock beside the conversation: tabs in the board's order, one pane (or two, split). */
export function Dock({ sessionId }: { sessionId: string }) {
  const c = useBackend();
  const { dock, activePane, split, set, toggle, dockMax } = useUi();
  const browsing = useSessions(s => s.open[sessionId]?.browsing?.url ?? "");
  const popOut = (p: PaneId) => void (p === "browser" ? openWebWindow(browsing || "https://duckduckgo.com", sessionId) : openPaneWindow(p, sessionId));
  const folded = useUi(s => s.collapsed.dock);
  const running = useTasks(s => tasksFor(s.byId, sessionId).filter(t => t.status === "running").length);
  const [changed, setChanged] = useState(0);
  const [menu, setMenu] = useState<{ pane: PaneId; x: number; y: number } | null>(null);

  useEffect(() => {
    const load = () => void c.call("changes.list", { sessionId }).then(r => setChanged(r.files.length)).catch(() => {});
    load();
    void useTasks.getState().load(c, sessionId).catch(() => {});
    return c.onEvent(e => { if (e.type === "changes" && e.sessionId === sessionId) load(); });
  }, [c, sessionId]);

  useEffect(() => {
    if (!menu) return;
    const close = () => setMenu(null);
    window.addEventListener("click", close);
    return () => window.removeEventListener("click", close);
  }, [menu]);

  const badge: Partial<Record<PaneId, number>> = { changes: changed, tasks: running };
  const tabs = PANES.filter(p => dock.includes(p));

  // Folded: a strip of the pane icons; any of them opens its pane and unfolds the dock.
  if (folded) {
    return (
      <aside className="dock dock-strip" aria-label="Panes">
        <button type="button" className="ib sm" aria-label="Expand panes" title="Expand panes" onClick={() => toggle("dock", false)}><Icon name="panelRightOpen" /></button>
        {tabs.map(p => {
          const [label, icon] = PANE_META[p];
          return (
            <button key={p} type="button" className={p === activePane ? "ib sm on" : "ib sm"} aria-label={`Open ${label}`} title={label}
              onClick={() => { set({ activePane: p }); toggle("dock", false); }}>
              <Icon name={icon} size={15} />{badge[p] ? <span className="n">{badge[p]}</span> : null}
            </button>
          );
        })}
      </aside>
    );
  }

  return (
    <aside className={dockMax ? "dock dock-max" : "dock"} aria-label="Panes" style={dockMax ? { flex: 1, width: "auto" } : { width: "clamp(300px, 36%, 560px)", flex: "none" }}>
      {!dockMax && <EdgeGrip panel="dock" edge="left" />}
      <div className="dock-tabs row" style={{ gap: 6 }}>
        <nav className="seg" aria-label="Panes">
          {tabs.map(p => {
            const [label, icon] = PANE_META[p];
            const on = p === activePane;
            return (
              <button key={p} type="button" className={on ? "on" : ""} aria-label={label} aria-current={on ? "page" : undefined} title={label}
                onClick={() => set({ activePane: p, split: split === p ? null : split })}
                onContextMenu={e => { e.preventDefault(); setMenu({ pane: p, x: e.clientX, y: e.clientY }); }}>
                <Icon name={icon} size={15} />
                {badge[p] ? <span className="n">{badge[p]}</span> : null}
              </button>
            );
          })}
        </nav>
        <span className="dock-acts row">
        <button type="button" className="ib sm" aria-label={`Open ${PANE_META[activePane][0]} in its own window`} title="Open in its own window"
          onClick={() => popOut(activePane)}><Icon name="external" size={14} /></button>
        <button type="button" className="ib sm" aria-label={dockMax ? "Restore panes" : "Maximize panes"} aria-pressed={dockMax} title={dockMax ? "Restore" : "Maximize"}
          onClick={() => set({ dockMax: !dockMax })}><Icon name={dockMax ? "restore" : "maximize"} size={14} /></button>
        {!dockMax && <button type="button" className="ib sm" aria-label="Collapse panes" title="Collapse panes" onClick={() => toggle("dock", true)}><Icon name="panelRightClose" size={15} /></button>}
        </span>
      </div>
      <Pane pane={activePane} sessionId={sessionId} />
      {split && split !== activePane && (
        <>
          <div className="dock-sub" style={{ borderTop: "1px solid var(--line)" }}>
            {PANE_META[split][0]}<span className="grow" />
            <button type="button" className="ib sm" aria-label="Close split" onClick={() => set({ split: null })}><Icon name="x" size={13} /></button>
          </div>
          <Pane pane={split} sessionId={sessionId} />
        </>
      )}
      {menu && (
        <div className="menu" role="menu" style={{ left: menu.x, top: menu.y }} onClick={e => e.stopPropagation()}>
          <button type="button" role="menuitem" disabled={menu.pane === activePane} onClick={() => { set({ split: menu.pane }); setMenu(null); }}>Split</button>
          {/* The browser's page is a child of the main window; it cannot follow the pane into another one. */}
          <button type="button" role="menuitem" onClick={() => { popOut(menu.pane); setMenu(null); }}>Open in its own window</button>
          <button type="button" role="menuitem" onClick={() => { set({ activePane: menu.pane, dockMax: !dockMax }); setMenu(null); }}>{dockMax ? "Restore" : "Maximize"}</button>
        </div>
      )}
    </aside>
  );
}
