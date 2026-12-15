import { VoiceOverlay } from "@/voice/VoiceOverlay";
import { Welcome } from "@/onboarding/Welcome";
import { useProfile } from "@/store/profile";
import { WindowBubble } from "@/bubble/WindowBubble";
import { AgentsCanvas } from "@/canvases/AgentsCanvas";
import { ModelsCanvas } from "@/canvases/ModelsCanvas";
import { ToolsCanvas } from "@/canvases/ToolsCanvas";
import { lazy, Suspense, useEffect } from "react";
import { NewSession } from "@/newsession/NewSession";
import { useNotifications } from "@/native/notify";
import { useAutoUpdate } from "@/settings/useAutoUpdate";
import { Confirm } from "@/overlays/Confirm";
import { CortexModal } from "@/overlays/CortexModal";
import { Guard } from "./Guard";
import { CameraOverlay } from "@/overlays/CameraOverlay";
import { ScreenshotOverlay } from "@/overlays/ScreenshotOverlay";
import { ToolLibrary } from "@/overlays/ToolLibrary";
import { SessionView } from "@/session/SessionView";
import { SettingsModal } from "@/settings/SettingsModal";
import { routeSessionId, useUi } from "@/store/ui";
import { Banner } from "./Banner";
import { useBoot } from "./boot";
import { Rail } from "./Rail";
import { ExpandSessions, Sidebar } from "./Sidebar";
import { Toasts } from "./Toasts";
import { useLive } from "./useLive";
import { useAutoRefresh } from "@/lib/refresh";
import { useBackend } from "@/rpc/BackendProvider";

// The 3D memory graph needs WebGL; load the memory canvas only when it is opened.
const MemoryCanvas = lazy(() => import("@/canvases/MemoryCanvas").then(m => ({ default: m.MemoryCanvas })));

const SHORTCUTS: [string, string][] = [
  ["Ctrl K", "Find a session"], ["Enter", "Send"], ["Shift Enter", "New line"], ["Esc", "Deny the open ask; close a dialog"],
];

export function AppFrame() {
  useLive();
  useAutoRefresh(useBackend());
  useNotifications();
  useAutoUpdate();
  const route = useUi(s => s.route);
  const overlay = useUi(s => s.overlay);
  const settingsTab = useUi(s => s.settingsTab);
  const setUi = useUi(s => s.set);
  const collapsed = useUi(s => s.collapsed);
  const toggle = useUi(s => s.toggle);
  const booted = useBoot(s => s.booted);
  const profile = useProfile(s => s.p);
  const cl = useBackend();
  useEffect(() => {
    void useProfile.getState().load(cl);
    return cl.onEvent(e => { if (e.type === "profile") useProfile.getState().put(e.profile); });
  }, [cl]);
  // Ctrl B folds the sessions list, as in most editors; Ctrl Shift B the page's right-hand panel (the dock, or a canvas inspector).
  const right = route.view === "session" || route.view === "new" ? "dock" : "inspector";
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if (!(e.ctrlKey || e.metaKey) || e.altKey || e.key.toLowerCase() !== "b") return;
      e.preventDefault();
      toggle(e.shiftKey ? right : "sidebar");
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [toggle, right]);
  // Side panels fold on a narrow window and come back when it widens, unless Nate decided otherwise.
  useEffect(() => {
    const fit = () => useUi.getState().fit(window.innerWidth);
    fit();
    window.addEventListener("resize", fit);
    return () => window.removeEventListener("resize", fit);
  }, []);

  const body = route.view === "session" || route.view === "new" ? (
    <div className={collapsed.sidebar ? "app g-session sb-off" : "app g-session"}>
      <Rail />
      {!collapsed.sidebar && <Sidebar />}
      <div className="col" style={{ height: "100%", position: "relative", minWidth: 0 }}>
        {route.view === "new" && <ExpandSessions floating />}
        {route.view === "session" ? <SessionView key={route.id} id={route.id} /> : <NewSession />}
      </div>
    </div>
  ) : (
    <div className={collapsed.inspector ? "app g-canvas insp-off" : "app g-canvas"}>
      <Rail />
      {route.view === "agents" ? <AgentsCanvas key={route.sessionId} sessionId={route.sessionId} />
        : route.view === "tools" ? <ToolsCanvas key={route.sessionId} sessionId={route.sessionId} />
        : route.view === "models" ? <ModelsCanvas key={route.sessionId} sessionId={route.sessionId} />
        : <Suspense fallback={null}><MemoryCanvas key={route.sessionId} sessionId={route.sessionId} /></Suspense>}
    </div>
  );

  if (!booted) return <Banner />;
  return (
    <>
      <Guard name="Herzian Code">{body}</Guard>
      <Banner />
      <WindowBubble />
      {settingsTab && <Guard name="Settings" onClose={() => setUi({ settingsTab: null })}><SettingsModal tab={settingsTab} /></Guard>}
      <Toasts />
      {profile && !profile.onboarded && <Welcome />}
      {overlay === "screenshot" && <ScreenshotOverlay />}
      {overlay === "camera" && <CameraOverlay />}
      {overlay === "tools" && <ToolLibrary />}
      {overlay === "voice" && routeSessionId(route) && <Guard name="Voice" onClose={() => setUi({ overlay: null })}><VoiceOverlay sessionId={routeSessionId(route)!} /></Guard>}
      {overlay === "cortex" && <Guard name="Switch cortex" onClose={() => setUi({ overlay: null })}><CortexModal sessionId={routeSessionId(route) ?? ""} /></Guard>}
      {overlay === "help" && (
        <Confirm title="Keyboard" confirmLabel="Done" onConfirm={() => setUi({ overlay: null })} onCancel={() => setUi({ overlay: null })}
          body={<div className="col" style={{ gap: 6 }}>{SHORTCUTS.map(([k, v]) => <div key={k} className="row"><span className="kbd" style={{ marginLeft: 0 }}>{k}</span>{v}</div>)}</div>} />
      )}
    </>
  );
}
