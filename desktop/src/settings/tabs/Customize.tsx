import { useEffect, useState } from "react";
import type { Connector } from "@/contract/types";
import { Icon, type IconName } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { Rows, Sec, Switch } from "../Rows";

const LOOK: Record<string, [IconName, string]> = { github: ["github", "var(--text)"], aretlyx: ["sparkles", "var(--acc)"], postgres: ["db", "var(--mind)"] };
const NOTE_TAG: Record<string, string> = { yours: "tag g", "forged by Alpha": "tag v", off: "tag g" };

/** SettingsCustomize.dc.html: connectors, skills and plugins from connectors.list. */
export function CustomizeTab() {
  const c = useBackend();
  const [items, setItems] = useState<Connector[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const load = () => c.call("connectors.list", {}).then(setItems).catch(e => setErr(String(e)));
  useEffect(() => { void load(); }, [c]); // eslint-disable-line react-hooks/exhaustive-deps
  const toggle = async (id: string, enabled: boolean) => {
    try { await c.call("connectors.toggle", { id, enabled }); await load(); } catch (e) { setErr(String(e)); }
  };
  const connectors = items.filter(x => x.kind !== "skill");
  const skills = items.filter(x => x.kind === "skill");
  const later = <span className="tag g">Coming later</span>;

  return (
    <>
      <Sec title="Connectors" action={<span className="row" style={{ gap: 8 }}>{later}<button type="button" className="btn sm" disabled><Icon name="plus" size={14} /> Add MCP server</button></span>}>
        <div className="connector-grid">
          {connectors.map(x => {
            const [icon, color] = LOOK[x.id] ?? ["plug", "var(--text-2)"];
            return (
              <div key={x.id} className="card connector" data-connector={x.id}>
                <div className="row">
                  <span className="ic" style={{ color }}><Icon name={icon} size={17} /></span>
                  <b style={{ fontWeight: 600 }}>{x.name}</b>
                  <span style={{ marginLeft: "auto" }}>
                    {x.enabled ? <span className="tag l">connected</span>
                      : <button type="button" className="btn sm" aria-label={`Connect ${x.name}`} onClick={() => void toggle(x.id, true)}>Connect</button>}
                  </span>
                </div>
                <span className="muted" style={{ fontSize: 12.5 }}>{x.perms}</span>
                {x.enabled && <button type="button" className="linkish" style={{ alignSelf: "flex-start", fontSize: 12 }} onClick={() => void toggle(x.id, false)}>Disconnect</button>}
              </div>
            );
          })}
        </div>
      </Sec>
      <Sec title="Skills" action={<span className="row" style={{ gap: 8 }}>{later}<button type="button" className="btn sm" disabled><Icon name="plus" size={14} /> New skill</button></span>}>
        <div className="list">
          {skills.map(x => (
            <div key={x.id} className="li" style={{ alignItems: "center" }}>
              <span className={x.enabled ? "dot done" : "dot"} />
              <div className="t"><div className="mono" style={{ fontSize: 13 }}>{x.name}</div><div>{x.perms}</div></div>
              {(x.note || !x.enabled) && <span className={NOTE_TAG[x.enabled ? x.note ?? "" : "off"] ?? "tag g"}>{x.enabled ? x.note : "off"}</span>}
              <Switch label={x.name} on={x.enabled} onChange={v => void toggle(x.id, v)} />
            </div>
          ))}
        </div>
      </Sec>
      <Sec title="Plugins"><Rows tab="customize" section="Plugins" /></Sec>
      {err && <span className="tag r" role="alert">{err}</span>}
    </>
  );
}
