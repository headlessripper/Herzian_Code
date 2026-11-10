import { useEffect, useState } from "react";
import type { CortexRef } from "@/contract/types";
import { useBackend } from "@/rpc/BackendProvider";
import { Rows, Sec } from "../Rows";

/** SettingsCode.dc.html, plus the spec's Tools, Pull requests and Local development rows. */
export function CodeTab() {
  const c = useBackend();
  const [cortexes, setCortexes] = useState<CortexRef[]>([]);
  useEffect(() => { void c.call("cortex.list", {}).then(setCortexes).catch(() => {}); }, [c]);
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
      <Sec title="Local development"><Rows tab="code" section="Local development" /></Sec>
    </>
  );
}
