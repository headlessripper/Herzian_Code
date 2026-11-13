import { useEffect, useState } from "react";
import type { Connector, MarketPlugin, PluginView } from "@/contract/types";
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
  const [f, setF] = useState({ name: "", command: "", description: "", instructions: "", url: "", auth: "" });
  const [transport, setTransport] = useState<"stdio" | "http">("stdio");
  const field = (k: keyof typeof f) => ({ value: f[k], onChange: (e: { target: { value: string } }) => setF({ ...f, [k]: e.target.value }) });
  const close = () => { setForm(null); setF({ name: "", command: "", description: "", instructions: "", url: "", auth: "" }); };
  const addServer = async () => {
    try {
      if (transport === "http") {
        const tok = f.auth.trim();
        const headers = tok ? { Authorization: tok.includes(" ") ? tok : `Bearer ${tok}` } : undefined;
        await c.call("connectors.add", { name: f.name.trim(), url: f.url.trim(), ...(headers ? { headers } : {}) });
      } else {
        const [command, ...args] = splitArgs(f.command);
        await c.call("connectors.add", { name: f.name.trim(), command: command ?? "", args });
      }
      close(); await load();
    } catch (e) { setErr(String((e as Error).message ?? e)); }
  };
  const restart = async (id: string) => { try { await c.call("connectors.restart", { id }); await load(); } catch (e) { setErr(String(e)); } };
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
            <nav className="seg" aria-label="Transport" style={{ alignSelf: "flex-start" }}>
              <button type="button" className={transport === "stdio" ? "on" : ""} aria-pressed={transport === "stdio"} onClick={() => setTransport("stdio")}>Local command</button>
              <button type="button" className={transport === "http" ? "on" : ""} aria-pressed={transport === "http"} onClick={() => setTransport("http")}>Remote URL</button>
            </nav>
            <label>Server name<input className="field" aria-label="Server name" placeholder="Files" {...field("name")} /></label>
            {transport === "stdio"
              ? <label>Command<input className="field mono" aria-label="Command" placeholder="npx -y @modelcontextprotocol/server-filesystem C:/projects" {...field("command")} /></label>
              : <>
                <label>URL<input className="field mono" aria-label="URL" placeholder="https://mcp.example.com/mcp" {...field("url")} /></label>
                <label>Token (optional)<input className="field mono" type="password" autoComplete="off" aria-label="Token" placeholder="Sent as Authorization: Bearer …" {...field("auth")} /></label>
              </>}
            <span className="muted" style={{ fontSize: 12 }}>
              {transport === "stdio"
                ? "Alpha starts it and lists its tools. npx needs Node.js and uvx needs uv; if one is missing the card says how to install it."
                : "A Streamable HTTP MCP server. Every call still goes through your permission mode."}
            </span>
            <div className="row" style={{ justifyContent: "flex-end", gap: 8 }}>
              <button type="button" className="btn sm ghost" onClick={close}>Cancel</button>
              <button type="submit" className="btn sm pri" disabled={!f.name.trim() || !(transport === "stdio" ? f.command.trim() : f.url.trim())}>Add server</button>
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
                {x.command && <span className="mono dim ellipsis" style={{ fontSize: 11 }} title={x.command}>{x.command}</span>}
                {x.note && /error|fail|missing|not found|install/i.test(x.note)
                  ? <span className="tag r" style={{ whiteSpace: "normal" }}>{x.note}</span>
                  : <span className="muted" style={{ fontSize: 12.5 }}>{x.note ? x.note : x.tools.length ? `${x.tools.length} tools · ${x.perms}` : x.perms}</span>}
                {x.plugin && <span className="tag l" style={{ alignSelf: "flex-start" }}>from {x.plugin}</span>}
                <span className="row" style={{ gap: 10 }}>
                  {x.kind === "mcp" && x.enabled && <button type="button" className="linkish" style={{ fontSize: 12 }} aria-label={`Restart ${x.name}`} onClick={() => void restart(x.id)}>Restart</button>}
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

/** Plugins: what is installed (bundled ones included), installing from any source, and marketplaces to browse. */
function PluginList({ onChange }: { onChange: () => void }) {
  const c = useBackend();
  const [list, setList] = useState<PluginView[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [source, setSource] = useState("");
  const [markets, setMarkets] = useState<string[]>([]);
  const [market, setMarket] = useState<string | null>(null);
  const [listing, setListing] = useState<MarketPlugin[] | null>(null);
  const [q, setQ] = useState("");
  const load = () => c.call("plugins.list", {}).then(setList).catch(() => {});
  useEffect(() => {
    void load();
    void c.call("plugins.marketplaces", {}).then(setMarkets).catch(() => {});
  }, [c]); // eslint-disable-line react-hooks/exhaustive-deps
  const run = async (key: string, fn: () => Promise<unknown>) => {
    setBusy(key); setErr(null);
    try { await fn(); await load(); onChange(); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); } finally { setBusy(null); }
  };
  const act = (p: PluginView) => run(p.id, () => c.call(p.installed ? "plugins.remove" : "plugins.install", { id: p.id }));
  const browse = async (repo: string) => {
    setMarket(repo); setListing(null); setErr(null);
    try { setListing((await c.call("plugins.browse", { repo })).plugins); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); setListing([]); }
  };
  const [show, setShow] = useState<"All" | "Installed" | "Skills" | "MCP">("All");
  const shown = list.filter(p => show === "All" || (show === "Installed" ? p.installed : show === "MCP" ? p.servers.length > 0 : p.skills.length > 0));
  const have = new Set(list.filter(p => p.installed).map(p => p.name.toLowerCase()));
  const found = (listing ?? []).filter(p => !q || `${p.name} ${p.description}`.toLowerCase().includes(q.toLowerCase()));
  return (
    <div className="col" style={{ gap: 14 }}>
      <form className="row" style={{ gap: 8 }} onSubmit={e => { e.preventDefault(); if (source.trim()) void run("source", async () => { await c.call("plugins.install", { source: source.trim() }); setSource(""); }); }}>
        <input className="field mono grow" aria-label="Install from" value={source} onChange={e => setSource(e.target.value)}
          placeholder="owner/repo, a GitHub URL, a folder, or name@marketplace" />
        <button type="submit" className="btn sm pri" disabled={!source.trim() || busy === "source"}><Icon name="download" size={13} /> {busy === "source" ? "Installing…" : "Install"}</button>
      </form>
      <span className="dim" style={{ fontSize: 11.5, marginTop: -8 }}>Claude Code plugins work as they are: their skills, agents, commands and MCP servers all load.</span>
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
          const mcp = p.servers.length > 0 && !p.skills.length;
          const bundled = p.source === "bundled";
          const parts = [p.skills.length && `${p.skills.length} skills`, p.agents?.length && `${p.agents.length} agents`,
            p.commands?.length && `${p.commands.length} commands`, p.servers.length && `${p.servers.length} MCP`].filter(Boolean).join(" · ");
          return (
            <div key={p.id} className={p.installed ? "card plugin on" : "card plugin"} data-plugin={p.id}>
              <div className="row" style={{ gap: 12, alignItems: "flex-start" }}>
                <span className={mcp ? "pl-ic mcp" : "pl-ic"} aria-hidden><Icon name={mcp ? "plug" : "sparkles"} size={18} /></span>
                <div className="col" style={{ gap: 3, minWidth: 0, flex: 1 }}>
                  <b className="pl-name">{p.name.replace(/\s*\(MCP\)$/, "")}{p.version && <span className="dim mono" style={{ fontSize: 11, marginLeft: 6 }}>{p.version}</span>}</b>
                  <span className="pl-kind">{parts || "empty"}{bundled ? " · built in" : ""}</span>
                </div>
                {p.installed && <Switch label={`Enable ${p.name}`} on={p.enabled !== false} onChange={v => void run(p.id, () => c.call("plugins.toggle", { id: p.id, enabled: v }))} />}
              </div>
              <p className="pl-desc">{p.description}</p>
              <div className="row wrap" style={{ gap: 6 }}>
                {p.skills.slice(0, 8).map(x => <span key={`s${x}`} className="pl-chip"><Icon name="sparkles" size={11} />{x}</span>)}
                {p.skills.length > 8 && <span className="pl-chip">+{p.skills.length - 8}</span>}
                {(p.agents ?? []).map(x => <span key={`a${x}`} className="pl-chip"><Icon name="user" size={11} />{x}</span>)}
                {p.servers.map(x => <span key={`m${x}`} className="pl-chip"><Icon name="plug" size={11} />{x}</span>)}
              </div>
              <div className="pl-foot">
                {!(bundled && p.id === "superpowers" && p.installed) && <button type="button" className={p.installed ? "btn sm ghost" : "btn sm pri"} disabled={busy === p.id} aria-label={`${p.installed ? "Remove" : "Install"} ${p.name}`}
                  onClick={() => void act(p)}>
                  {busy === p.id ? (p.installed ? "Removing…" : "Installing…") : p.installed ? "Remove" : <><Icon name="download" size={13} /> Install</>}
                </button>}
              </div>
            </div>
          );
        })}
        {shown.length === 0 && <div className="muted" style={{ fontSize: 13 }}>Nothing here yet.</div>}
      </div>
      {markets.length > 0 && (
        <div className="col" style={{ gap: 10 }}>
          <span className="row wrap" style={{ gap: 8 }}>
            <span className="label">Marketplaces</span>
            {markets.map(m => (
              <button key={m} type="button" className={market === m ? "chip on" : "chip"} aria-pressed={market === m} onClick={() => void browse(m)}>
                <Icon name="github" size={13} /> {m}
              </button>
            ))}
          </span>
          {market && listing === null && <span className="muted" style={{ fontSize: 12.5 }}>Reading {market}…</span>}
          {market && listing && (
            <>
              <input className="field" type="search" aria-label="Search the marketplace" placeholder={`Search ${listing.length} plugins`} value={q} onChange={e => setQ(e.target.value)} />
              <div className="list market-list">
                {found.map(p => (
                  <div key={p.name} className="li" style={{ alignItems: "center" }}>
                    <div className="t"><div style={{ fontWeight: 600, fontSize: 13 }}>{p.name}{p.category && <span className="dim" style={{ marginLeft: 6, fontSize: 11 }}>{p.category}</span>}</div><div>{p.description}</div></div>
                    {have.has(p.name.toLowerCase())
                      ? <span className="tag g">installed</span>
                      : <button type="button" className="btn sm" disabled={busy === p.name || !p.source} aria-label={`Install ${p.name} from ${market}`}
                        onClick={() => void run(p.name, () => c.call("plugins.install", { source: p.source }))}>
                        {busy === p.name ? "Installing…" : "Install"}</button>}
                  </div>
                ))}
                {!found.length && <div className="muted" style={{ fontSize: 13, padding: 10 }}>No plugins match.</div>}
              </div>
            </>
          )}
        </div>
      )}
      {err && <span className="tag r" role="alert" style={{ whiteSpace: "normal" }}>{err}</span>}
    </div>
  );
}
