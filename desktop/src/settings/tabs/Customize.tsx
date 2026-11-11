import { useEffect, useState } from "react";
import type { Connector } from "@/contract/types";
import { Icon, type IconName } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { Sec, Switch } from "../Rows";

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
  useEffect(() => c.onEvent(e => { if (e.type === "connectors.changed") void load(); }), [c]); // eslint-disable-line react-hooks/exhaustive-deps
  const connectors = items.filter(x => x.kind !== "skill");
  const skills = items.filter(x => x.kind === "skill");
  const [form, setForm] = useState<"mcp" | "skill" | null>(null);
  const [f, setF] = useState({ name: "", command: "", description: "", instructions: "" });
  const field = (k: keyof typeof f) => ({ value: f[k], onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }) });
  const close = () => { setForm(null); setF({ name: "", command: "", description: "", instructions: "" }); };
  const addServer = async () => {
    const [command, ...args] = splitArgs(f.command);
    try { await c.call("connectors.add", { name: f.name.trim(), command: command ?? "", args }); close(); await load(); } catch (e) { setErr(String((e as Error).message ?? e)); }
  };
  const addSkill = async () => {
    try { await c.call("skills.create", { name: f.name.trim(), description: f.description.trim(), instructions: f.instructions.trim() }); close(); await load(); }
    catch (e) { setErr(String((e as Error).message ?? e)); }
  };
  const remove = async (id: string) => { try { await c.call("connectors.remove", { id }); await load(); } catch (e) { setErr(String(e)); } };

  return (
    <>
      <Sec title="Connectors" action={<button type="button" className="btn sm" aria-expanded={form === "mcp"} onClick={() => setForm(form === "mcp" ? null : "mcp")}><Icon name="plus" size={14} /> Add MCP server</button>}>
        {form === "mcp" && (
          <form className="card add-form" onSubmit={e => { e.preventDefault(); void addServer(); }}>
            <label>Server name<input className="field" aria-label="Server name" placeholder="Files" {...field("name")} /></label>
            <label>Command<input className="field mono" aria-label="Command" placeholder="npx -y @modelcontextprotocol/server-filesystem C:/projects" {...field("command")} /></label>
            <span className="muted" style={{ fontSize: 12 }}>A stdio MCP server. Alpha starts it now and lists its tools; every call still goes through your permission mode.</span>
            <div className="row" style={{ justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="btn sm ghost" onClick={close}>Cancel</button>
              <button type="submit" className="btn sm pri" disabled={!f.name.trim() || !f.command.trim()}>Add server</button>
            </div>
          </form>
        )}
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
                <span className="muted" style={{ fontSize: 12.5 }}>{x.note ? x.note : x.tools.length ? `${x.tools.length} tools · ${x.perms}` : x.perms}</span>
                <span className="row" style={{ gap: 10 }}>
                  {x.enabled && x.id !== "builtin" && <button type="button" className="linkish" style={{ fontSize: 12 }} onClick={() => void toggle(x.id, false)}>Disconnect</button>}
                  {x.kind === "mcp" && <button type="button" className="linkish" style={{ fontSize: 12 }} aria-label={`Remove ${x.name}`} onClick={() => void remove(x.id)}>Remove</button>}
                </span>
              </div>
            );
          })}
        </div>
      </Sec>
      <Sec title="Skills" action={<button type="button" className="btn sm" aria-expanded={form === "skill"} onClick={() => setForm(form === "skill" ? null : "skill")}><Icon name="plus" size={14} /> New skill</button>}>
        {form === "skill" && (
          <form className="card add-form" onSubmit={e => { e.preventDefault(); void addSkill(); }}>
            <label>Skill name<input className="field mono" aria-label="Skill name" placeholder="commit-lf" {...field("name")} /></label>
            <label>What it is for<input className="field" aria-label="What it is for" placeholder="Commit with LF line endings" {...field("description")} /></label>
            <label>Instructions<textarea className="field" aria-label="Instructions" rows={4} placeholder="What Alpha should do when this applies." {...field("instructions")} /></label>
            <div className="row" style={{ justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="btn sm ghost" onClick={close}>Cancel</button>
              <button type="submit" className="btn sm pri" disabled={!f.name.trim() || !f.instructions.trim()}>Save skill</button>
            </div>
          </form>
        )}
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
      <Sec title="Plugins"><PluginList onChange={() => void load()} /></Sec>
      {err && <span className="tag r" role="alert">{err}</span>}
    </>
  );
}

/** "npx -y pkg 'C:/my dir'" -> ["npx", "-y", "pkg", "C:/my dir"]: spaces split, quotes group. */
export function splitArgs(line: string): string[] {
  const out: string[] = [];
  for (const m of line.matchAll(/"([^"]*)"|'([^']*)'|(\S+)/g)) out.push(m[1] ?? m[2] ?? m[3]);
  return out;
}

type Plugin = { id: string; name: string; description: string; installed: boolean; skills: string[]; servers: string[] };

/** Browse plugins: bundles of skills and MCP servers, installed and removed in one go. */
function PluginList({ onChange }: { onChange: () => void }) {
  const c = useBackend();
  const [list, setList] = useState<Plugin[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const load = () => c.call("plugins.list", {}).then(setList).catch(() => {});
  useEffect(() => { void load(); }, [c]); // eslint-disable-line react-hooks/exhaustive-deps
  const act = async (p: Plugin) => {
    setBusy(p.id);
    try { await c.call(p.installed ? "plugins.remove" : "plugins.install", { id: p.id }); await load(); onChange(); } finally { setBusy(null); }
  };
  const [show, setShow] = useState<"All" | "Installed" | "Skills" | "MCP">("All");
  const shown = list.filter(p => show === "All" || (show === "Installed" ? p.installed : show === "MCP" ? p.servers.length > 0 : p.skills.length > 0));
  return (
    <div className="col" style={{ gap: 12 }}>
      <div className="row" style={{ gap: 10 }}>
        <nav className="seg" aria-label="Show plugins">
          {(["All", "Installed", "Skills", "MCP"] as const).map(f => (
            <button key={f} type="button" className={show === f ? "on" : ""} aria-pressed={show === f} onClick={() => setShow(f)}>{f}</button>
          ))}
        </nav>
        <span className="muted" style={{ fontSize: 12.5, marginLeft: "auto" }}>{list.filter(p => p.installed).length} of {list.length} installed</span>
      </div>
      <div className="plugin-grid">
        {shown.map(p => {
          const mcp = p.servers.length > 0;
          return (
            <div key={p.id} className={p.installed ? "card plugin on" : "card plugin"} data-plugin={p.id}>
              <div className="row" style={{ gap: 12, alignItems: "flex-start" }}>
                <span className={mcp ? "pl-ic mcp" : "pl-ic"} aria-hidden><Icon name={mcp ? "plug" : "sparkles"} size={18} /></span>
                <div className="col" style={{ gap: 3, minWidth: 0, flex: 1 }}>
                  <b className="pl-name">{p.name.replace(/\s*\(MCP\)$/, "")}</b>
                  <span className="pl-kind">{mcp ? "MCP server" : p.skills.length === 1 ? "Skill" : `${p.skills.length} skills`}</span>
                </div>
                {p.installed && <span className="pl-on" title="Installed"><Icon name="check" size={12} /> Installed</span>}
              </div>
              <p className="pl-desc">{p.description}</p>
              <div className="row wrap" style={{ gap: 6 }}>
                {p.skills.map(x => <span key={`s${x}`} className="pl-chip"><Icon name="sparkles" size={11} />{x}</span>)}
                {p.servers.map(x => <span key={`m${x}`} className="pl-chip"><Icon name="plug" size={11} />{x}</span>)}
              </div>
              <div className="pl-foot">
                <button type="button" className={p.installed ? "btn sm ghost" : "btn sm pri"} disabled={busy === p.id} aria-label={`${p.installed ? "Remove" : "Install"} ${p.name}`}
                  onClick={() => void act(p)}>
                  {busy === p.id ? (p.installed ? "Removing…" : "Installing…") : p.installed ? "Remove" : <><Icon name="download" size={13} /> Install</>}
                </button>
              </div>
            </div>
          );
        })}
        {shown.length === 0 && <div className="muted" style={{ fontSize: 13 }}>Nothing here yet.</div>}
      </div>
    </div>
  );
}
