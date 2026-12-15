import { useEffect, useRef } from "react";
import type { BackendUpdateStatus } from "@/contract/types";
import { sidecarAvailable, sidecarRestart } from "@/native/sidecar";
import { useBackend } from "@/rpc/BackendProvider";
import { useSettings } from "@/store/settings";

const LOOK_MS = 30_000;

/** With automatic updates on, a backend version the backend installed by itself is switched to once nothing is
 *  running: the app restarts its backend, which then runs the new one (sidecar.rs reads current.json). */
export function useAutoUpdate() {
  const c = useBackend();
  const done = useRef("");
  useEffect(() => {
    if (!sidecarAvailable()) return;
    let alive = true;
    const consider = (s: BackendUpdateStatus) => {
      const v = s.progress.version ?? "";
      if (!alive || !s.auto || s.progress.state !== "ready" || !v || done.current === v || s.busy) return;
      if (useSettings.getState().values["updates.auto"] === false) return;
      done.current = v;
      void sidecarRestart().catch(() => { done.current = ""; });
    };
    const off = c.onEvent(e => { if (e.type === "app.update") consider(e.update); });
    const t = setInterval(() => { void c.call("app.updateStatus", {}).then(consider).catch(() => {}); }, LOOK_MS);
    return () => { alive = false; off(); clearInterval(t); };
  }, [c]);
}
