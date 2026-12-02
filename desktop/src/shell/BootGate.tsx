import { useEffect, useState, type ReactNode } from "react";
import type { BootStatus } from "@/contract/types";
import { HerzianMark } from "@/lib/mark";
import { env } from "@/lib/env";
import { useBackend } from "@/rpc/BackendProvider";
import { RpcError } from "@/rpc/client";

const MB = 1e6;
const mb = (n: number) => Math.round(n / MB).toLocaleString();

/** Holds the app until the backend is ready. On the first launch the backend downloads Herzian's models, once:
 * this screen shows which one and how far along, then the app opens on its own. */
export function BootGate({ children }: { children: ReactNode }) {
  const client = useBackend();
  const [status, setStatus] = useState<BootStatus | null>(null);

  useEffect(() => {
    let alive = true;
    let timer: ReturnType<typeof setTimeout> | undefined;
    const again = () => { if (alive) timer = setTimeout(ask, env.BOOT_POLL_MS); };
    const ask = () => {
      client.call("app.status", {}).then(
        s => { if (!alive) return; setStatus(s); if (!s.ready) again(); },
        e => {
          if (!alive) return;
          if (e instanceof RpcError && e.code === -32601) setStatus({ ready: true, stage: "ready" });   // an older backend
          else again();                                                                                 // not listening yet
        });
    };
    ask();
    return () => { alive = false; if (timer) clearTimeout(timer); };
  }, [client]);

  if (status?.ready) return <>{children}</>;
  return <BootScreen status={status} />;
}

export function BootScreen({ status }: { status: BootStatus | null }) {
  const p = status?.progress ?? null;
  const pct = p && p.total > 0 ? Math.min(100, Math.floor((p.done / p.total) * 100)) : null;
  return (
    <div className="boot" role="status" aria-live="polite">
      <div className="boot-card">
        <div className="boot-mark"><HerzianMark size={44} /></div>
        <h1 className="boot-title">Herzian Code</h1>
        <p className="boot-stage">{status ? status.stage : "Starting…"}</p>
        {pct !== null && p && (
          <>
            <div className="boot-bar" role="progressbar" aria-label="Model download" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
              <div className={`boot-fill${p.error ? " bad" : ""}`} style={{ width: `${pct}%` }} />
            </div>
            <p className="boot-detail">{pct}% · {mb(p.done)} of {mb(p.total)} MB</p>
            {p.error
              ? <p className="boot-error">{p.error}</p>
              : <p className="boot-note">This happens once. The models stay in your models folder and are reused from then on.</p>}
          </>
        )}
      </div>
    </div>
  );
}
