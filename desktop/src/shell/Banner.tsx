import { useEffect, useState } from "react";
import { env } from "@/lib/env";
import { sidecarAvailable, sidecarStatus, type SidecarStatus } from "@/native/sidecar";
import { useBackend, useConnection } from "@/rpc/BackendProvider";
import { BootOverlay } from "./BootOverlay";
import { useBoot } from "./boot";

const POLL_MS = 2000;

/** Until Alpha is ready: the booting screen. While the socket is down it says why (the app's
 *  sidecar is starting, or could not start and where its log is); once the socket is up and the
 *  mind is still loading it shows what is booting, then fades away. */
export function Banner() {
  const c = useBackend();
  const state = useConnection();
  const [side, setSide] = useState<SidecarStatus | null>(null);
  const [stage, setStage] = useState<string | null>(null);     // null: not asked yet; "ready" once booted

  useEffect(() => {
    if (state === "open" || !sidecarAvailable()) return;
    let gone = false;
    const look = () => { sidecarStatus().then(s => { if (!gone) setSide(s); }).catch(() => {}); };
    look();
    const t = setInterval(look, POLL_MS);
    return () => { gone = true; clearInterval(t); };
  }, [state]);

  useEffect(() => {
    if (state !== "open") { setStage(null); return; }
    let gone = false;
    const ask = () => {
      c.call("app.status", {}).then(
        s => { if (gone) return; setStage(s.ready ? "ready" : s.stage); if (!s.ready) setTimeout(ask, env.BOOT_POLL_MS); },
        () => { if (!gone) setStage("ready"); },              // an older sidecar without app.status is ready when it answers
      );
    };
    ask();
    return () => { gone = true; };
  }, [c, state]);

  const setBooted = useBoot(b => b.setBooted);
  useEffect(() => { if (state === "open" && stage === "ready") setBooted(); }, [state, stage, setBooted]);

  if (state === "open" && stage === "ready") return null;
  if (state === "open") return <BootOverlay title="Booting Alpha" detail={stage ? `${stage[0].toUpperCase()}${stage.slice(1)}…` : "Waking up…"} />;
  if (side?.error) return <BootOverlay failed title="Alpha couldn't start" detail={`AlphaVectis (Alpha's mind) could not start: ${side.error}.` + (side.log ? ` Log: ${side.log}` : "")} />;
  if (side?.managed && !side.running) return <BootOverlay title="Booting Alpha" detail="Starting AlphaVectis…" />;
  return <BootOverlay title="Booting Alpha" detail="Herzian Code isn't running. Retrying…" />;
}
