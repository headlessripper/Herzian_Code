import { useEffect, useState } from "react";
import { useConnection } from "@/rpc/BackendProvider";
import { sidecarAvailable, sidecarStatus, type SidecarStatus } from "@/native/sidecar";

const POLL_MS = 2000;

export function Banner() {
  const state = useConnection();
  const [side, setSide] = useState<SidecarStatus | null>(null);
  useEffect(() => {
    if (state === "open" || !sidecarAvailable()) return;
    let gone = false;
    const look = () => { sidecarStatus().then(s => { if (!gone) setSide(s); }).catch(() => {}); };
    look();
    const t = setInterval(look, POLL_MS);
    return () => { gone = true; clearInterval(t); };
  }, [state]);
  if (state === "open") return null;
  let text = "Alpha Code isn't running. Retrying…";
  if (side?.error) text = `Alpha's backend could not start: ${side.error}.` + (side.log ? ` Log: ${side.log}` : "");
  else if (side?.managed && !side.running) text = "Starting Alpha's backend…";
  return <div className="banner" role="status">{text}</div>;
}
