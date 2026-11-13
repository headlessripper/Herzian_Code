import { useTick } from "@/lib/refresh";
import { useEffect, useState } from "react";
import type { CortexRef } from "@/contract/types";
import { useBackend } from "@/rpc/BackendProvider";
import { useSettings } from "@/store/settings";
import { Rows, Sec } from "../Rows";

/** SettingsCode.dc.html, plus the spec's Tools, Pull requests and Local development rows. */
export function CodeTab() {
  const c = useBackend();
  const [cortexes, setCortexes] = useState<CortexRef[]>([]);
  const tick = useTick();
  useEffect(() => { void c.call("cortex.list", {}).then(setCortexes).catch(() => {}); }, [c, tick]);
  return (
    <>
      <Sec title="Cortex">
        <Rows tab="code" section="Cortex" custom={{
          "code.defaultCortex": ({ def, value, change }) => (
            <select className="field" aria-label={def.label} value={String(value ?? "")} onChange={e => change(e.target.value)} style={{ width: 240 }}>
              {cortexes.filter(x => x.available !== false).map(x => <option key={x.id} value={x.id}>{x.label} &middot; {x.where}</option>)}
              {!cortexes.some(x => x.id === value) && value != null && <option value={String(value)}>{String(value)}</option>}
            </select>
          ),
        }} />
      </Sec>
      <Sec title="Sessions">
        <Rows tab="code" section="Sessions" custom={{
          "code.budgets": ({ def, value, change }) => {
            const v = Array.isArray(value) ? value : ["", "", ""];
            const names = ["Steps", "Minutes", "Dollars"];
            return (
              <div className="row">
                {names.map((n, i) => (
                  <input key={n} className="field" aria-label={`${def.label}: ${n}`} defaultValue={v[i] ?? ""} style={{ width: i === 0 ? 100 : 84 }}
                    onBlur={e => { if (e.target.value !== v[i]) change(v.map((x, j) => (j === i ? e.target.value : x))); }} />
                ))}
              </div>
            );
          },
        }} />
      </Sec>
      <Sec title="Commands"><Rows tab="code" section="Commands" /></Sec>
      <Sec title="Tools"><Rows tab="code" section="Tools" /></Sec>
      <Sec title="Pull requests"><Rows tab="code" section="Pull requests" /></Sec>
      <Sec title="Local development"><Rows tab="code" section="Local development" /><RemoteLinks /></Sec>
    </>
  );
}

/** Under the Remote Control switch: each device's link, while the phone page runs. */
function RemoteLinks() {
  const c = useBackend();
  const on = useSettings(s => s.values["code.remoteControl"]);
  const devices = useSettings(s => s.values["alpha.tokens"]);
  const [st, setSt] = useState<{ running: boolean; links: { device: string; url: string }[]; error?: string } | null>(null);
  useEffect(() => { void c.call("remote.status", {}).then(setSt).catch(() => {}); }, [c, on, devices]);
  if (!st || (!st.running && !st.error)) return null;
  return (
    <div className="remote-links" role="region" aria-label="Remote Control links">
      {st.error && <span className="tag r">{st.error}</span>}
      {st.links.map(l => (
        <div key={l.device} className="row" style={{ gap: 10 }}>
          <span style={{ minWidth: 110 }}>{l.device}</span>
          <input className="field mono" readOnly value={l.url} aria-label={`Link for ${l.device}`} style={{ flex: 1, minWidth: 0 }} onFocus={e => e.target.select()} />
          <button type="button" className="btn sm" onClick={() => void navigator.clipboard?.writeText(l.url)}>Copy</button>
        </div>
      ))}
      <span className="muted" style={{ fontSize: 12 }}>Open a link on a phone on the same Wi-Fi. Add or remove devices in Your Alpha &gt; Devices.</span>
    </div>
  );
}
