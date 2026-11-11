import { useEffect } from "react";
import { useBackend } from "@/rpc/BackendProvider";
import { applyEvent } from "@/store/events";
import { useSessions } from "@/store/sessions";
import type { PaneId } from "@/store/ui";
import { PANES } from "@/store/ui";
import { Banner } from "@/shell/Banner";
import { useBoot } from "@/shell/boot";
import { WindowControls } from "@/shell/WindowControls";
import { Pane } from "./Dock";

/** A pane in its own window (?pane=<id>&session=<id>): just that pane, kept live. */
export function PaneWindow({ pane, sessionId }: { pane: PaneId; sessionId: string }) {
  const c = useBackend();
  const booted = useBoot(s => s.booted);
  useEffect(() => {
    if (!booted) return;
    const off = c.onEvent(applyEvent);
    void useSessions.getState().openSession(c, sessionId).catch(() => {});
    return off;
  }, [c, sessionId, booted]);
  if (!booted) return <Banner />;
  return (
    <>
      <div className="app" style={{ display: "flex" }}>
        <aside className="dock" style={{ flex: 1, borderLeft: 0 }}><Pane pane={pane} sessionId={sessionId} /></aside>
      </div>
      <Banner />
      <WindowControls />
    </>
  );
}

/** The pane a window was opened for, if its URL names a valid one. */
export function paneFromUrl(search: string): { pane: PaneId; sessionId: string } | null {
  const q = new URLSearchParams(search);
  const pane = q.get("pane") as PaneId | null, sessionId = q.get("session");
  return pane && sessionId && PANES.includes(pane) ? { pane, sessionId } : null;
}
