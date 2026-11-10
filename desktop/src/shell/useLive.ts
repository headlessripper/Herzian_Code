import { useEffect } from "react";
import { useBackend } from "@/rpc/BackendProvider";
import { applyEvent } from "@/store/events";
import { useSessions } from "@/store/sessions";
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
      const id = routeSessionId(useUi.getState().route);
      if (id) useSessions.getState().openSession(c, id).catch(() => {});
    });
    return () => { offEvents(); offState(); };
  }, [c]);

  useEffect(() => {
    const id = routeSessionId(route);
    if (id && !useSessions.getState().open[id]) useSessions.getState().openSession(c, id).catch(() => {});
  }, [c, route]);
}
