import { useEffect, useState } from "react";
import type { CortexRef } from "@/contract/types";
import { Icon, type IconName } from "@/lib/icons";
import { bridgeHardware, fitsLocal, type Hardware } from "@/native/hw";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";

const GROUPS: [CortexRef["where"], string, IconName, string][] = [
  ["local", "Local · Ollama", "cpu", "var(--mind)"],
  ["remote", "This network", "globe", "var(--acc)"],
  ["frontier", "Frontier", "sparkles", "var(--acc-3)"],
];

/**
 * Cortex.dc.html: pick the model Alpha thinks with, from the next step. The top bar pill changes when the backend's
 * mission event says so, never before.
 */
export function CortexModal({ sessionId }: { sessionId: string }) {
  const c = useBackend();
  const setUi = useUi(s => s.set);
  const mission = useSessions(s => s.open[sessionId]?.mission);
  const [list, setList] = useState<CortexRef[]>([]);
  const [hw, setHw] = useState<Hardware | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [newToo, setNewToo] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const current = mission?.cortex.id;

  const close = () => setUi({ overlay: null });
  useEffect(() => {
    useUi.setState(s => ({ modals: s.modals + 1 }));
    return () => useUi.setState(s => ({ modals: Math.max(0, s.modals - 1) }));
  }, []);
  useEffect(() => {
    void c.call("cortex.list", {}).then(setList).catch(e => setErr(String(e)));
    bridgeHardware().then(setHw).catch(() => {});
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setUi({ overlay: null }); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [c, setUi]);

  const vram = hw?.gpus.reduce((m, g) => Math.max(m, g.vramMb), 0) ?? 0;
  const fitTag = (x: CortexRef): string | null => {
    if (x.where !== "local") return null;
    const fits = vram && x.sizeGb != null ? fitsLocal(vram, x.sizeGb) : x.fitsGpu;
    return fits == null ? null : fits ? "fits this GPU" : "too big for this GPU";
  };
  const cost = (x: CortexRef) => (x.costPerMTok != null ? `$${x.costPerMTok} / M tokens` : "free");
  const chosen = pick ?? current ?? null;

  const go = async () => {
    if (!chosen || chosen === current) return;
    setBusy(true);
    try {
      await c.call("cortex.switch", { sessionId, cortexId: chosen, newSessionsToo: newToo });
      close();
    } catch (e) {
      setErr(e instanceof Error ? e.message : String(e)); setBusy(false);
    }
  };

  return (
    <>
      <div className="scrim" onClick={close} aria-hidden />
      <div className="modal cortex-modal" role="dialog" aria-modal="true" aria-label="Switch cortex">
        <div className="mhead" style={{ height: "auto", padding: "22px 26px 16px", border: 0, alignItems: "flex-start" }}>
          <div className="col" style={{ gap: 4 }}>
            <b style={{ fontSize: 20, fontWeight: 600 }}>Switch cortex</b>
            <span className="muted" style={{ fontSize: 13 }}>The mind, its memory and the mission stay. Only the model it thinks with changes, from the next step.</span>
          </div>
          <button type="button" className="ib" style={{ marginLeft: "auto" }} aria-label="Close" onClick={close}><Icon name="x" /></button>
        </div>
        <div className="col" style={{ gap: 10, padding: "0 26px 10px", overflow: "auto" }} role="radiogroup" aria-label="Cortex">
          {GROUPS.map(([where, title, icon, color]) => {
            const rows = list.filter(x => x.where === where);
            if (!rows.length) return null;
            return (
              <div key={where} className="col" style={{ gap: 8 }}>
                <span className="label">{title}</span>
                {rows.map(x => {
                  const off = x.available === false;
                  const on = chosen === x.id;
                  const tag = fitTag(x);
                  return (
                    <label key={x.id} className={`cortex-row${on ? " on" : ""}${off ? " off" : ""}`}>
                      <input type="radio" name="cortex" className="sr-only" value={x.id} checked={on} disabled={off} onChange={() => setPick(x.id)} />
                      <span className="radio" aria-hidden>{on && <i />}</span>
                      <span className="ic" style={{ color }}><Icon name={icon} size={17} /></span>
                      <span className="col grow" style={{ gap: 4 }}>
                        <span className="row"><b style={{ fontWeight: 600, fontSize: 14 }}>{x.label}</b>{x.detail && <span className="mono dim" style={{ fontSize: 11.5 }}>{x.detail}</span>}</span>
                        <span className="row wrap" style={{ gap: 6 }}>
                          {x.contextK != null && <span className="cx">{x.contextK}k context</span>}
                          {x.tokPerSec != null && <span className="cx">{x.tokPerSec} tok/s</span>}
                          {x.record && <span className="cx">{x.record}</span>}
                          {tag && <span className={tag.startsWith("fits") ? "tag g" : "tag a"}>{tag}</span>}
                          <span className="cx">{cost(x)}</span>
                          {off && <span className="cx">at deployment</span>}
                        </span>
                      </span>
                      <span className="muted" style={{ fontSize: 12, textAlign: "right", maxWidth: 170 }}>{x.id === current ? "current" : x.note}</span>
                    </label>
                  );
                })}
              </div>
            );
          })}
          {err && <span className="tag r">{err}</span>}
        </div>
        <div className="row" style={{ padding: "14px 26px", borderTop: "1px solid var(--line)", gap: 12 }}>
          <span className="muted" style={{ fontSize: 13 }}>Apply to</span>
          <nav className="seg" aria-label="Apply to">
            <button type="button" className={newToo ? "" : "on"} aria-pressed={!newToo} onClick={() => setNewToo(false)}>This session</button>
            <button type="button" className={newToo ? "on" : ""} aria-pressed={newToo} onClick={() => setNewToo(true)}>New sessions too</button>
          </nav>
          <span className="muted" style={{ fontSize: 12.5, marginLeft: 12 }}>Specialists keep their own routing.</span>
        </div>
        <div className="row" style={{ padding: "14px 26px 20px", justifyContent: "flex-end", gap: 10 }}>
          <button type="button" className="btn ghost" onClick={close}>Cancel</button>
          <button type="button" className="btn pri" disabled={busy || !chosen || chosen === current} onClick={() => void go()}>
            Switch at step {(mission?.step ?? 0) + 1} <Icon name="arrow" size={15} />
          </button>
        </div>
      </div>
    </>
  );
}
