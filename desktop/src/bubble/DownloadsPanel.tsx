import { useEffect, useState } from "react";
import type { Download } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { downloadCancel, downloadOpen, downloadReveal, downloadStart } from "@/native/downloads";
import { useBackend } from "@/rpc/BackendProvider";
import { useLocalDownloads } from "@/store/downloads";
import { useUi } from "@/store/ui";
import { PanelFrame } from "./PanelFrame";

export function bytes(n: number): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)} MB`;
  if (n >= 1e3) return `${Math.round(n / 1e3)} KB`;
  return `${n} B`;
}

const left = (s?: number | null) => (s == null ? "" : s < 60 ? `${Math.round(s)}s left` : s < 3600 ? `${Math.round(s / 60)} min left` : `${(s / 3600).toFixed(1)} h left`);

/**
 * Bubble.dc.html "Downloads": every download in the app comes through here. Files Alpha asks for come down only after
 * Allow; models from the store show here too, with pause, resume and cancel. Both pick up from the byte they reached
 * when the connection drops, by themselves.
 */
export function DownloadsPanel({ side, top, onClose }: { side: "left" | "right"; top: number; onClose: () => void }) {
  const c = useBackend();
  const [list, setList] = useState<Download[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const local = useLocalDownloads(s => s.byId);
  const patch = useLocalDownloads(s => s.patch);

  useEffect(() => {
    void c.call("downloads.list", {}).then(setList).catch(() => {});
    return c.onEvent(e => {
      if (e.type === "download") setList(cur => cur.some(d => d.id === e.download.id) ? cur.map(d => (d.id === e.download.id ? e.download : d)) : [...cur, e.download]);
    });
  }, [c]);

  const allow = async (d: Download) => {
    await c.call("downloads.answer", { id: d.id, allow: true });
    if (!d.url) return; // the backend fetches it (an Ollama pull, a pip install)
    patch(d.id, { received: 0, startedAt: Date.now() });
    downloadStart(d.id, d.url, d.name, ev => {
      if (ev.event === "started") patch(d.id, { total: ev.total });
      else if (ev.event === "progress") patch(d.id, { received: ev.received, note: "" });
      else if (ev.event === "retrying") patch(d.id, { received: ev.received, note: `Connection dropped; picking up from ${bytes(ev.received)} (try ${ev.attempt})` });
      else patch(d.id, { received: ev.received, path: ev.path, note: "" });
    }).then(path => patch(d.id, { path })).catch((e: unknown) => {
      if (e instanceof Error && e.name !== "DesktopOnly") patch(d.id, { error: e.message });
    });
  };
  const deny = (d: Download) => void c.call("downloads.answer", { id: d.id, allow: false });
  const model = (method: "models.pause" | "models.resume" | "models.cancel", d: Download) => {
    setErr(null);
    void c.call(method, { id: d.id }).catch(e => setErr(e instanceof Error ? e.message : String(e)));
  };
  const toModels = () => { useUi.getState().go({ view: "models", sessionId: "" }); onClose(); };

  const shown = list.filter(d => d.state !== "cancelled");
  const asked = shown.filter(d => d.state === "asked").length;
  const active = shown.filter(d => d.state === "running").length;
  return (
    <PanelFrame label="Downloads" icon="download" color="var(--mind)" side={side} top={top} onClose={onClose}
      meta={asked ? `${asked} ${asked === 1 ? "needs" : "need"} your yes` : active ? `${active} downloading` : "Alpha asks for each"}>
      {err && <span className="tag r" role="alert" style={{ whiteSpace: "normal" }}>{err}</span>}
      {shown.length === 0 && <div className="muted" style={{ fontSize: 12.5 }}>Nothing downloaded yet.</div>}
      {shown.map(d => {
        const l = local[d.id];
        const total = l?.total ?? d.sizeBytes, done = l ? l.received : d.doneBytes;
        const pct = Math.min(100, Math.round((done / Math.max(1, total)) * 100));
        const finished = d.state === "done" || Boolean(l?.path);
        const isModel = d.kind === "model";
        const speed = isModel ? d.speedMbS : l?.startedAt ? done / 1e6 / Math.max(1, (Date.now() - l.startedAt) / 1000) : 0;
        const note = (isModel ? d.note : l?.note) || "";
        return (
          <div key={d.id} data-download={d.id} className="dl-row col" style={{ gap: 6 }} role="group" aria-label={d.name}>
            {d.state === "asked" ? (
              <>
                <div className="row" style={{ fontSize: 13 }}>{d.name}<span className="tag a" style={{ marginLeft: "auto" }}>needs your yes</span></div>
                <span className="muted" style={{ fontSize: 12 }}>{d.source} &middot; {d.why} &middot; {bytes(d.sizeBytes)}</span>
                <div className="row">
                  <button type="button" className="btn pri sm" onClick={() => void allow(d)}>Allow</button>
                  <button type="button" className="btn sm ghost" onClick={() => deny(d)}>Deny</button>
                </div>
              </>
            ) : finished ? (
              <div className="row" style={{ fontSize: 13, gap: 6 }}>
                <span className="dot done" /><span className="dl-name" title={d.name}>{d.name}</span>
                {l?.path ? (
                  <span className="row" style={{ marginLeft: "auto", gap: 4 }}>
                    <button type="button" className="btn sm ghost" onClick={() => void downloadOpen(l.path!)}>Open</button>
                    <button type="button" className="btn sm ghost" onClick={() => void downloadReveal(l.path!)}>Show</button>
                  </span>
                ) : isModel ? (
                  <button type="button" className="btn sm ghost" style={{ marginLeft: "auto" }} aria-label={`Show ${d.name} in Models`} onClick={toModels}>Models</button>
                ) : <span className="mono dim" style={{ marginLeft: "auto", fontSize: 11 }}>done</span>}
              </div>
            ) : d.state === "running" || d.state === "paused" || (isModel && d.state === "failed") ? (
              <>
                <div className="row" style={{ fontSize: 13, gap: 6 }}>
                  {isModel && <Icon name="box" size={13} />}
                  <span className="dl-name" title={d.name}>{d.name}</span>
                  <span className="mono dim" style={{ marginLeft: "auto", fontSize: 11, whiteSpace: "nowrap" }}>{bytes(done)} / {bytes(total)}</span>
                </div>
                <div className={`bar${d.state === "paused" ? " paused" : ""}`} role="progressbar" aria-label={`${d.name} progress`} aria-valuenow={pct}>
                  <i style={{ width: `${pct}%` }} />
                </div>
                <div className="row muted" style={{ fontSize: 12, gap: 4, flexWrap: "wrap" }}>
                  <span style={{ minWidth: 0 }}>
                    {d.state === "paused" ? `Paused at ${pct}%` : d.state === "failed" ? "Stopped" : d.verifying ? "Checking the file…" : `${pct}%${speed ? ` · ${speed.toFixed(1)} MB/s` : ""}${isModel && d.etaS != null ? ` · ${left(d.etaS)}` : ""}`}
                    {" · "}{d.source}
                  </span>
                  <span className="row" style={{ marginLeft: "auto", gap: 4 }}>
                    {isModel && d.state === "running" && !d.verifying && <button type="button" className="btn sm ghost" aria-label={`Pause ${d.name}`} onClick={() => model("models.pause", d)}>Pause</button>}
                    {isModel && (d.state === "paused" || d.state === "failed") && <button type="button" className="btn sm" aria-label={`Resume ${d.name}`} onClick={() => model("models.resume", d)}>Resume</button>}
                    {isModel && <button type="button" className="btn sm ghost" aria-label={`Cancel ${d.name}`} onClick={() => model("models.cancel", d)}>Cancel</button>}
                    {!isModel && l && <button type="button" className="btn sm ghost" onClick={() => void downloadCancel(d.id)}>Cancel</button>}
                  </span>
                </div>
                {note && <span className="dl-note" role="status">{note}</span>}
                {(d.error || l?.error) && <span className="tag r" style={{ whiteSpace: "normal" }}>{d.error || l?.error}</span>}
              </>
            ) : (
              <div className="row dim" style={{ fontSize: 13 }}><span className="dot" />{d.name}<span className="mono" style={{ marginLeft: "auto", fontSize: 11 }}>{d.state}</span></div>
            )}
          </div>
        );
      })}
    </PanelFrame>
  );
}
