import { useEffect, useState } from "react";
import type { BackendUpdateStatus } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { appVersion, runInstaller, sidecarAvailable } from "@/native/sidecar";
import { useBackend } from "@/rpc/BackendProvider";
import { BackendUpdate } from "../BackendUpdate";
import { Rows, Sec } from "../Rows";

const vnum = (v: string) => (v.match(/\d+/g) ?? []).slice(0, 4).map(Number);
/** a > b by their numbers ("0.10.0" > "0.9.9"). */
export function newer(a: string, b: string): boolean {
  const x = vnum(a), y = vnum(b);
  for (let i = 0; i < Math.max(x.length, y.length); i++) if ((x[i] ?? 0) !== (y[i] ?? 0)) return (x[i] ?? 0) > (y[i] ?? 0);
  return false;
}

/** Settings > Updates: the app and its backend ship apart and each is kept current from GitHub releases. */
export function UpdatesTab() {
  return (
    <>
      <Sec title="Automatic updates"><Rows tab="updates" section="Automatic updates" /></Sec>
      <AppUpdate />
      <BackendUpdate />
    </>
  );
}

/** The window itself: its version, and the newest installer when it is newer (downloaded, then run). */
function AppUpdate() {
  const c = useBackend();
  const [mine, setMine] = useState("");
  const [s, setS] = useState<BackendUpdateStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { void appVersion().then(setMine).catch(() => {}); }, []);
  useEffect(() => { void c.call("app.updateStatus", {}).then(setS).catch(() => {}); }, [c]);
  useEffect(() => c.onEvent(e => { if (e.type === "app.update") setS(e.update); }), [c]);
  if (!sidecarAvailable() || !mine) return null;
  const app = s?.app;
  const out = !!app?.latest && newer(app.latest, mine);
  const p = app?.progress;
  const run = async (f: () => Promise<unknown>) => { setErr(null); try { await f(); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } };
  return (
    <Sec title="Herzian Code app">
      <div className="col" style={{ gap: 8, fontSize: 13 }}>
        <span className="row wrap" style={{ gap: 8 }}>
          <b>Version {mine}</b><span className="cx">the window</span>
          {app?.latest && !out && <span className="tag g">up to date</span>}
          {out && <span className="tag a">{app!.latest} is out</span>}
        </span>
        {p?.state === "downloading" && <span className="muted">Downloading {app!.file} · {p.doneMb ?? 0} of {p.totalMb ?? app!.sizeMb} MB</span>}
        {p?.state === "error" && <span className="tag r" style={{ whiteSpace: "normal" }}>The download did not finish: {p.error}</span>}
        {out && (
          <span className="row wrap" style={{ gap: 8 }}>
            {p?.state === "ready" && p.path
              ? <button type="button" className="btn sm pri" onClick={() => void run(() => runInstaller(p.path!))}><Icon name="refresh" size={13} /> Install {app!.latest} and restart</button>
              : <button type="button" className="btn sm pri" disabled={p?.state === "downloading"} onClick={() => void run(() => c.call("app.downloadUpdate", {}))}>
                  <Icon name="download" size={13} /> Download {app!.latest} ({app!.sizeMb} MB)</button>}
            <span className="muted">Your sessions, settings and models stay; the installer only replaces the app.</span>
          </span>
        )}
        {err && <span className="tag r">{err}</span>}
      </div>
    </Sec>
  );
}
