import { useEffect, useRef, useState, type ReactNode } from "react";
import type { BootStatus } from "@/contract/types";
import { HerzianMark } from "@/lib/mark";
import { env } from "@/lib/env";
import { backendInstall, sidecarAvailable, sidecarRestart, sidecarStatus } from "@/native/sidecar";
import { useBackend } from "@/rpc/BackendProvider";
import { RpcError } from "@/rpc/client";

const MB = 1e6;
const mb = (n: number) => (n / MB).toLocaleString(undefined, { maximumFractionDigits: 0 });

type Setup = { state: "checking" | "installing" | "ok" | "error"; status: BootStatus | null; error: string; retry: () => void };

/** The first run of the installed app: there is no backend yet (it ships apart, so it can update on its own).
 *  Fetch the newest one from GitHub, check it, then start it; everything else waits for this. */
function useBackendSetup(): Setup {
  const [state, setState] = useState<Setup["state"]>(sidecarAvailable() ? "checking" : "ok");
  const [status, setStatus] = useState<BootStatus | null>(null);
  const [error, setError] = useState("");
  const [round, setRound] = useState(0);
  useEffect(() => {
    if (!sidecarAvailable()) return;
    let alive = true;
    void (async () => {
      try {
        const s = await sidecarStatus();
        if (!s.missing) { if (alive) setState("ok"); return; }
      } catch { if (alive) setState("ok"); return; }
      if (!alive) return;
      setState("installing"); setError("");
      let file = "", total = 0, version = "";
      const show = (stage: string, done = 0) => setStatus({
        ready: false, stage, progress: total > 0 ? { message: "", file, done, total, error: "" } : null });
      try {
        await backendInstall(e => {
          if (!alive) return;
          if (e.event === "looking") show("Looking for the newest Herzian backend");
          else if (e.event === "started") { file = e.file; total = e.total; version = e.version; show(`Downloading Herzian's backend ${version}`); }
          else if (e.event === "progress") show(`Downloading Herzian's backend ${version}`, e.received);
          else if (e.event === "retrying") show(`The connection dropped; picking up again (try ${e.attempt})`, e.received);
          else if (e.event === "verifying") { total = 0; show("Checking the download"); }
          else if (e.event === "installing") show("Installing the backend");
          else show("Starting the backend");
        });
        await sidecarRestart();
        if (alive) setState("ok");
      } catch (e) {
        if (alive) { setState("error"); setError(e instanceof Error ? e.message : String(e)); }
      }
    })();
    return () => { alive = false; };
  }, [round]);
  return { state, status, error, retry: () => setRound(r => r + 1) };
}

/** Holds the app until the backend is ready. On the first launch the app fetches its backend, then the backend
 * downloads Herzian's models, once: this screen shows which one and how far along, then the app opens on its own. */
export function BootGate({ children }: { children: ReactNode }) {
  const setup = useBackendSetup();
  if (setup.state === "ok") return <Booting>{children}</Booting>;
  if (setup.state === "error") {
    return <BootScreen status={null} failed title="Herzian couldn't set up its backend" detail={setup.error}
      action={{ label: "Try again", run: setup.retry }} />;
  }
  return <BootScreen status={setup.status} detail={setup.status ? undefined : "Getting ready…"}
    note="This happens once. Herzian's backend updates itself from now on; if the download is interrupted it picks up where it stopped." />;
}

function Booting({ children }: { children: ReactNode }) {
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

/** Download speed from successive progress reports, smoothed; null until two reports are in. */
function useRate(done: number | null): number | null {
  const last = useRef<{ t: number; done: number } | null>(null);
  const [rate, setRate] = useState<number | null>(null);
  useEffect(() => {
    if (done == null) { last.current = null; return; }
    const now = performance.now();
    const prev = last.current;
    last.current = { t: now, done };
    if (!prev || done < prev.done || now - prev.t < 200) return;
    const r = ((done - prev.done) / (now - prev.t)) * 1000;
    setRate(x => (x == null ? r : x * 0.7 + r * 0.3));
  }, [done]);
  return rate;
}

function eta(seconds: number): string {
  if (!isFinite(seconds) || seconds <= 0) return "";
  if (seconds < 60) return `about ${Math.max(1, Math.round(seconds))} s left`;
  const m = Math.round(seconds / 60);
  return m < 60 ? `about ${m} min left` : `about ${Math.floor(m / 60)} h ${m % 60} min left`;
}

const cap = (s: string) => (s ? s[0].toUpperCase() + s.slice(1) : s);

/** The one boot screen: the backend starting, the mind loading, the first-run model download, or why it could not start. */
export function BootScreen({ status, title = "Herzian Code", detail, failed = false, note, action }:
  { status: BootStatus | null; title?: string; detail?: string; failed?: boolean; note?: string; action?: { label: string; run: () => void } }) {
  const p = status?.progress ?? null;
  const pct = p && p.total > 0 ? Math.min(100, Math.floor((p.done / p.total) * 100)) : null;
  const rate = useRate(p && !p.error ? p.done : null);
  const left = p && rate && rate > 0 ? eta((p.total - p.done) / rate) : "";
  const stage = detail ?? (status ? cap(status.stage) : "Starting…");
  const bad = failed || !!p?.error;
  return (
    <div className={`hb${bad ? " hb-bad" : ""}`} role="status" aria-live="polite">
      <div className="hb-glow" aria-hidden />
      <div className="hb-card">
        <div className="hb-logo">
          <span className="hb-mark"><HerzianMark size={40} /></span>
        </div>
        <h1 className="hb-title">{title}</h1>
        <p className="hb-stage">{stage}</p>
        {pct !== null && p ? (
          <div className="hb-dl">
            <div className="hb-dl-head">
              <span className="hb-file mono">{p.file}</span>
              <b className="hb-pct">{pct}%</b>
            </div>
            <div className="hb-bar" role="progressbar" aria-label="Model download" aria-valuemin={0} aria-valuemax={100} aria-valuenow={pct}>
              <div className={`hb-fill${p.error ? " bad" : ""}`} style={{ width: `${pct}%` }} />
            </div>
            <div className="hb-dl-foot">
              <span>{mb(p.done)} of {mb(p.total)} MB</span>
              <span>{p.error ? "" : [rate ? `${(rate / MB).toFixed(1)} MB/s` : "", left].filter(Boolean).join(" · ")}</span>
            </div>
            {p.error
              ? <p className="hb-error">{p.error}</p>
              : <p className="hb-note">{note ?? "This happens once. The models stay in your models folder and are reused from then on; if the download is interrupted it picks up where it stopped."}</p>}
          </div>
        ) : !bad && <div className="hb-indet" aria-hidden><span /></div>}
        {action && <button type="button" className="btn pri" style={{ marginTop: 14 }} onClick={action.run}>{action.label}</button>}
      </div>
    </div>
  );
}
