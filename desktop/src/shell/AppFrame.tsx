import { WindowBubble } from "@/bubble/WindowBubble";
import { AgentsCanvas } from "@/canvases/AgentsCanvas";
import { ToolsCanvas } from "@/canvases/ToolsCanvas";
import { lazy, Suspense, useEffect } from "react";
import { Icon } from "@/lib/icons";
import { NewSession } from "@/newsession/NewSession";
import { useNotifications } from "@/native/notify";
import { Confirm } from "@/overlays/Confirm";
import { CortexModal } from "@/overlays/CortexModal";
import { ScreenshotOverlay } from "@/overlays/ScreenshotOverlay";
import { SessionView } from "@/session/SessionView";
import { SettingsModal } from "@/settings/SettingsModal";
import { routeSessionId, useUi } from "@/store/ui";
import { Banner } from "./Banner";
import { Rail } from "./Rail";
import { Sidebar } from "./Sidebar";
import { Toasts } from "./Toasts";
import { useLive } from "./useLive";

// sigma needs WebGL at import time; load the memory canvas only when it is opened.
const MemoryCanvas = lazy(() => import("@/canvases/MemoryCanvas").then(m => ({ default: m.MemoryCanvas })));

const SHORTCUTS: [string, string][] = [
  ["Ctrl K", "Find a session"], ["Enter", "Send"], ["Shift Enter", "New line"], ["Esc", "Deny the open ask; close a dialog"],
];

export function AppFrame() {
  useLive();
  useNotifications();
  const route = useUi(s => s.route);
  const overlay = useUi(s => s.overlay);
  const settingsTab = useUi(s => s.settingsTab);
  const setUi = useUi(s => s.set);
  const collapsed = useUi(s => s.collapsed);
  const toggle = useUi(s => s.toggle);
  // Ctrl B folds the sessions list, as in most editors.
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => { if ((e.ctrlKey || e.metaKey) && !e.shiftKey && !e.altKey && e.key.toLowerCase() === "b") { e.preventDefault(); toggle("sidebar"); } };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggle]);

  const body = route.view === "session" || route.view === "new" ? (
    <div className={collapsed.sidebar ? "app g-session sb-off" : "app g-session"}>
      <Rail />
      {collapsed.sidebar ? (
        <div className="side-strip">
          <button type="button" className="ib sm" aria-label="Expand sessions" title="Expand sessions (Ctrl B)" onClick={() => toggle("sidebar", false)}><Icon name="panelLeftOpen" /></button>
        </div>
      ) : <Sidebar />}
      <div className="col" style={{ height: "100%" }}>
        {route.view === "session" ? <SessionView key={route.id} id={route.id} /> : <NewSession />}
      </div>
    </div>
  ) : (
    <div className={collapsed.inspector ? "app g-canvas insp-off" : "app g-canvas"}>
      <Rail />
      {route.view === "agents" ? <AgentsCanvas key={route.sessionId} sessionId={route.sessionId} />
        : route.view === "tools" ? <ToolsCanvas key={route.sessionId} sessionId={route.sessionId} />
        : <Suspense fallback={null}><MemoryCanvas key={route.sessionId} sessionId={route.sessionId} /></Suspense>}
    </div>
  );

  return (
    <>
      {body}
      <Banner />
      <WindowBubble />
      {settingsTab && <SettingsModal tab={settingsTab} />}
      <Toasts />
      {overlay === "screenshot" && <ScreenshotOverlay />}
      {overlay === "cortex" && routeSessionId(route) && <CortexModal sessionId={routeSessionId(route)!} />}
      {overlay === "help" && (
        <Confirm title="Keyboard" confirmLabel="Done" onConfirm={() => setUi({ overlay: null })} onCancel={() => setUi({ overlay: null })}
          body={<div className="col" style={{ gap: 6 }}>{SHORTCUTS.map(([k, v]) => <div key={k} className="row"><span className="kbd" style={{ marginLeft: 0 }}>{k}</span>{v}</div>)}</div>} />
      )}
    </>
  );
}
