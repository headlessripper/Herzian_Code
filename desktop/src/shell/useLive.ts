import { useTick } from "@/lib/refresh";
import { useEffect } from "react";
import { useBackend } from "@/rpc/BackendProvider";
import { applyEvent } from "@/store/events";
import { useSessions } from "@/store/sessions";
import { useSettings } from "@/store/settings";
import { routeSessionId, useUi } from "@/store/ui";

/** Keeps the stores in step with the backend: first load, events, the open session, and reconnects. */
export function useLive() {
  const c = useBackend();
  const route = useUi(s => s.route);

  useEffect(() => {
    const boot = async () => {
      await useSessions.getState().load(c);
      const ui = useUi.getState();
      if (!ui.autoRouted) {
        const list = useSessions.getState().list;
        const first = list.find(s => s.status === "running") ?? list.find(s => s.status === "waiting");
        if (first) ui.go({ view: "session", id: first.id });
        else useUi.setState({ autoRouted: true });
      }
    };
    const offEvents = c.onEvent(applyEvent);
    boot().catch(() => {});
    c.call("events.subscribe", {}).catch(() => {});
    const offState = c.onState(s => {
      if (s !== "open") return;
      boot().catch(() => {});
      // Anything may have happened while the socket was down: forget the other cached sessions so each is fetched
      // again when opened, refetch the one on screen, and catch up on settings (through the widening guard).
      const id = routeSessionId(useUi.getState().route);
      const open = useSessions.getState().open;
      useSessions.setState({ open: id && open[id] ? { [id]: open[id] } : {} });
      if (id) useSessions.getState().openSession(c, id).catch(() => {});
      if (useSettings.getState().loaded) useSettings.getState().refresh(c).catch(() => {});
    });
    return () => { offEvents(); offState(); };
  }, [c]);

  const tick = useTick();
  useEffect(() => {
    if (!tick) return;
    useSessions.getState().load(c).catch(() => {});
    if (useSettings.getState().loaded) useSettings.getState().refresh(c).catch(() => {});
  }, [c, tick]);

  useEffect(() => {
    const id = routeSessionId(route);
    if (id && !useSessions.getState().open[id]) useSessions.getState().openSession(c, id).catch(() => {});
  }, [c, route]);
}
