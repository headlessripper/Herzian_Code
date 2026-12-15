import { useEffect, useState } from "react";
import type { BackendUpdateStatus } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { sidecarAvailable, sidecarRestart } from "@/native/sidecar";
import { useBackend } from "@/rpc/BackendProvider";
import { Sec } from "./Rows";

const MODE: Record<BackendUpdateStatus["mode"], string> = {
  packaged: "installed app", git: "source checkout (git)", source: "source folder (no git)",
};

/** Herzian Code updates its own backend: the version running, a newer one when it is out, download, restart,
 *  and going back to the version before. The update button shows only when there is something newer. */
export function BackendUpdate() {
  const c = useBackend();
  const [s, setS] = useState<BackendUpdateStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  useEffect(() => { void c.call("app.updateStatus", {}).then(setS).catch(e => setErr(String(e?.message ?? e))); }, [c]);
  useEffect(() => c.onEvent(e => { if (e.type === "app.update") setS(e.update); }), [c]);
  const act = async (f: () => Promise<unknown>) => {
    setErr(null); setBusy(true);
    try { await f(); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(false); }
  };
  if (!s) return null;
  const p = s.progress;
  const working = ["checking", "downloading", "installing"].includes(p.state);
  return (
    <Sec title="Backend (AlphaVectis)">
      <div className="col" style={{ gap: 8, fontSize: 13 }}>
        <span className="row wrap" style={{ gap: 8 }}>
          <b>Version {s.version}</b><span className="cx">{MODE[s.mode]}</span>
          {!s.available && s.latest && !working && <span className="tag g">up to date</span>}
          {s.available && <span className="tag a">{s.latest} is out</span>}
        </span>
        {working && (
          <span className="muted">{p.state === "checking" ? "Looking for the newest version…" : p.state === "installing" ? "Installing and checking that it starts…"
            : `Downloading ${p.file ?? ""} · ${p.doneMb ?? 0} of ${p.totalMb ?? "?"} MB`}</span>
        )}
        {p.state === "ready" && (
          <span className="row wrap" style={{ gap: 8 }}>
            <span className="tag g">Version {p.version} is ready</span>
            {sidecarAvailable() && <button type="button" className="btn sm pri" onClick={() => void act(sidecarRestart)}><Icon name="refresh" size={13} /> Restart to use it</button>}
            {s.auto && s.busy && <span className="muted">It switches by itself once nothing is running.</span>}
          </span>
        )}
        {p.state === "error" && <span className="tag r" style={{ whiteSpace: "normal" }}>The update did not install: {p.error}</span>}
        {s.notes && s.available && <details><summary className="muted">What's new in {s.latest}</summary><pre className="mono" style={{ whiteSpace: "pre-wrap", fontSize: 12 }}>{s.notes}</pre></details>}
        <span className="row wrap" style={{ gap: 8 }}>
          {s.available && !working && p.state !== "ready" && (
            <button type="button" className="btn sm pri" disabled={busy} onClick={() => void act(() => c.call("app.update", {}))}><Icon name="download" size={13} /> Update to {s.latest}</button>
          )}
          <button type="button" className="linkish" disabled={busy || working} onClick={() => void act(() => c.call("app.updateCheck", {}).then(setS))}>check for updates</button>
          {(s.previous || (s.staged && s.mode !== "packaged")) && (
            <button type="button" className="linkish" onClick={() => void act(() => c.call("app.updateRollback", {}).then(setS))}>
              {s.previous ? `go back to ${s.previous}` : "go back to the installed version"}</button>
          )}
          {s.installed && s.installed.length > 0 && <span className="muted">On this computer: {s.installed.join(", ")}</span>}
          {s.error && <span className="muted" title={s.error}>{/no update source/.test(s.error) ? "No update source is set (HERZIAN_UPDATE_REPO below)." : "Could not reach the update server."}</span>}
        </span>
        {err && <span className="tag r">{err}</span>}
      </div>
    </Sec>
  );
}
