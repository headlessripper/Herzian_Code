import { WindowBubble } from "@/bubble/WindowBubble";
import { AgentsCanvas } from "@/canvases/AgentsCanvas";
import { ToolsCanvas } from "@/canvases/ToolsCanvas";
import { lazy, Suspense } from "react";
import { NewSession } from "@/newsession/NewSession";
import { Confirm } from "@/overlays/Confirm";
import { SessionView } from "@/session/SessionView";
import { useUi } from "@/store/ui";
import { Banner } from "./Banner";
import { Rail } from "./Rail";
import { Sidebar } from "./Sidebar";
import { useLive } from "./useLive";

// sigma needs WebGL at import time; load the memory canvas only when it is opened.
const MemoryCanvas = lazy(() => import("@/canvases/MemoryCanvas").then(m => ({ default: m.MemoryCanvas })));

const SHORTCUTS: [string, string][] = [
  ["Ctrl K", "Find a session"], ["Enter", "Send"], ["Shift Enter", "New line"], ["Esc", "Deny the open ask; close a dialog"],
];

export function AppFrame() {
  useLive();
  const route = useUi(s => s.route);
  const overlay = useUi(s => s.overlay);
  const setUi = useUi(s => s.set);

  const body = route.view === "session" || route.view === "new" ? (
    <div className="app g-session">
      <Rail />
      <Sidebar />
      <div className="col" style={{ height: "100%" }}>
        {route.view === "session" ? <SessionView key={route.id} id={route.id} /> : <NewSession />}
      </div>
    </div>
  ) : (
    <div className="app g-canvas">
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
      {overlay === "help" && (
        <Confirm title="Keyboard" confirmLabel="Done" onConfirm={() => setUi({ overlay: null })} onCancel={() => setUi({ overlay: null })}
          body={<div className="col" style={{ gap: 6 }}>{SHORTCUTS.map(([k, v]) => <div key={k} className="row"><span className="kbd" style={{ marginLeft: 0 }}>{k}</span>{v}</div>)}</div>} />
      )}
    </>
  );
}
