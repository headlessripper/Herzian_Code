import { useEffect, useState } from "react";
import type { Download } from "@/contract/types";
import { downloadCancel, downloadOpen, downloadReveal, downloadStart } from "@/native/downloads";
import { useBackend } from "@/rpc/BackendProvider";
import { PanelFrame } from "./PanelFrame";

export function bytes(n: number): string {
  if (n >= 1e9) return `${(n / 1e9).toFixed(1)} GB`;
  if (n >= 1e6) return `${(n / 1e6).toFixed(1)} MB`;
  if (n >= 1e3) return `${Math.round(n / 1e3)} KB`;
  return `${n} B`;
}

/** What this app itself is saving into Downloads, by download id. */
type Local = { received: number; total: number | null; path?: string; error?: string };

/** Bubble.dc.html "Downloads": Alpha asks for each. A file comes down only after Allow. */
export function DownloadsPanel({ side, top, onClose }: { side: "left" | "right"; top: number; onClose: () => void }) {
  const c = useBackend();
  const [list, setList] = useState<Download[]>([]);
  const [local, setLocal] = useState<Record<string, Local>>({});

  useEffect(() => {
    void c.call("downloads.list", {}).then(setList).catch(() => {});
    return c.onEvent(e => {
      if (e.type === "download") setList(cur => cur.some(d => d.id === e.download.id) ? cur.map(d => (d.id === e.download.id ? e.download : d)) : [...cur, e.download]);
    });
  }, [c]);

  const patch = (id: string, p: Partial<Local>) => setLocal(cur => ({ ...cur, [id]: { ...{ received: 0, total: null }, ...cur[id], ...p } }));
  const allow = async (d: Download) => {
    await c.call("downloads.answer", { id: d.id, allow: true });
    if (!d.url) return; // the backend fetches it (an Ollama pull, a pip install)
    patch(d.id, { received: 0 });
    downloadStart(d.id, d.url, d.name, ev => {
      if (ev.event === "started") patch(d.id, { total: ev.total });
      else if (ev.event === "progress") patch(d.id, { received: ev.received });
      else patch(d.id, { received: ev.received, path: ev.path });
    }).then(path => patch(d.id, { path })).catch((e: unknown) => {
      if (e instanceof Error && e.name !== "DesktopOnly") patch(d.id, { error: e.message });
    });
  };
  const deny = (d: Download) => void c.call("downloads.answer", { id: d.id, allow: false });

  const asked = list.filter(d => d.state === "asked").length;
  return (
    <PanelFrame label="Downloads" icon="download" color="var(--mind)" side={side} top={top} onClose={onClose}
      meta={asked ? `${asked} ${asked === 1 ? "needs" : "need"} your yes` : "Alpha asks for each"}>
      {list.length === 0 && <div className="muted" style={{ fontSize: 12.5 }}>Nothing downloaded yet.</div>}
      {list.map(d => {
        const l = local[d.id];
        const total = l?.total ?? d.sizeBytes, done = l ? l.received : d.doneBytes;
        const finished = d.state === "done" || Boolean(l?.path);
        return (
          <div key={d.id} data-download={d.id} className="col" style={{ gap: 6 }}>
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
              <div className="row" style={{ fontSize: 13 }}>
                <span className="dot done" />{d.name}
                {l?.path ? (
                  <span className="row" style={{ marginLeft: "auto", gap: 4 }}>
                    <button type="button" className="btn sm ghost" onClick={() => void downloadOpen(l.path!)}>Open</button>
                    <button type="button" className="btn sm ghost" onClick={() => void downloadReveal(l.path!)}>Show</button>
                  </span>
                ) : <span className="mono dim" style={{ marginLeft: "auto", fontSize: 11 }}>done</span>}
              </div>
            ) : d.state === "running" ? (
              <>
                <div className="row" style={{ fontSize: 13 }}>{d.name}<span className="mono dim" style={{ marginLeft: "auto", fontSize: 11 }}>{bytes(done)} / {bytes(total)}</span></div>
                <div className="bar" role="progressbar" aria-label={`${d.name} progress`} aria-valuenow={Math.round((done / Math.max(1, total)) * 100)}>
                  <i style={{ width: `${Math.min(100, (done / Math.max(1, total)) * 100)}%` }} />
                </div>
                <div className="row muted" style={{ fontSize: 12 }}>{d.source} &middot; {d.why}
                  {l && <button type="button" className="btn sm ghost" style={{ marginLeft: "auto" }} onClick={() => void downloadCancel(d.id)}>Cancel</button>}
                </div>
                {l?.error && <span className="tag r">{l.error}</span>}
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
