import { useCallback, useEffect, useState } from "react";
import type { CortexRef, ProviderModel } from "@/contract/types";
import { Icon, type IconName } from "@/lib/icons";
import { bridgeHardware, fitsLocal, type Hardware } from "@/native/hw";
import { openUrl } from "@/native/tauri";
import { useBackend } from "@/rpc/BackendProvider";
import { usePersisted } from "@/lib/persist";
import { useSessions } from "@/store/sessions";
import { useSettings } from "@/store/settings";
import { useUi } from "@/store/ui";

const GROUPS: [CortexRef["where"], string, IconName, string, string][] = [
  ["local", "On this PC", "cpu", "var(--mind)", "Free and private. Runs on your GPU or CPU."],
  ["frontier", "Frontier labs", "sparkles", "var(--acc-3)", "The labs' own APIs. Paste a key, pick a model."],
  ["remote", "Hosted APIs", "globe", "var(--acc)", "Routers and hosts serving many models with one key."],
];

/**
 * Pick the model Alpha thinks with. A pick applies at once and stays: everywhere (every open session, agents and new
 * sessions) unless "This session only" is chosen. Every row can be set up from here: the steps to get it running, the
 * key (the person types it; it goes to the OS keyring), the model, and a test call. The top bar pill changes when the
 * backend's mission event says so, never before.
 */
export function CortexModal({ sessionId }: { sessionId: string }) {
  const c = useBackend();
  const setUi = useUi(s => s.set);
  const mission = useSessions(s => s.open[sessionId]?.mission);
  const [list, setList] = useState<CortexRef[]>([]);
  const [hw, setHw] = useState<Hardware | null>(null);
  const [pick, setPick] = useState<string | null>(null);
  const [open, setOpen] = useState<string | null>(null);
  const [scope, setScope] = usePersisted<"everywhere" | "session">("cortex.scope", "everywhere");
  const [busy, setBusy] = useState(false);
  const [applied, setApplied] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [frontier, setFrontier] = useState(true);
  const fresh = !mission;    // no session: the pick is the default for new sessions
  const [dflt, setDflt] = useState<string | null>(null);
  const current = applied ?? mission?.cortex?.id ?? dflt ?? undefined;

  const close = () => setUi({ overlay: null });
  const reload = useCallback(() => c.call("cortex.list", {}).then(setList).catch(e => setErr(String(e))), [c]);
  useEffect(() => {
    useUi.setState(s => ({ modals: s.modals + 1 }));
    return () => useUi.setState(s => ({ modals: Math.max(0, s.modals - 1) }));
  }, []);
  useEffect(() => {
    void reload();
    void c.call("settings.get", {}).then(s => {
      setDflt(String(s["code.defaultCortex"] || s.defaultCortex || "llama-server") || null);
      setFrontier(s["code.frontier"] !== false);
    }).catch(() => {});
    bridgeHardware().then(setHw).catch(() => {});
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") setUi({ overlay: null }); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [c, setUi, reload]);

  const vram = hw?.gpus.reduce((m, g) => Math.max(m, g.vramMb), 0) ?? 0;
  const fitTag = (x: CortexRef): string | null => {
    if (x.where !== "local") return null;
    const fits = vram && x.sizeGb != null ? fitsLocal(vram, x.sizeGb) : x.fitsGpu;
    return fits == null ? null : fits ? "fits this GPU" : "too big for this GPU";
  };
  const cost = (x: CortexRef) => (x.costPerMTok != null ? `$${x.costPerMTok} / M tokens` : x.where === "local" ? "free" : null);
  const chosen = pick ?? current ?? null;
  const everywhere = fresh || scope === "everywhere";
  const label = (id: string) => list.find(x => x.id === id)?.label ?? id;

  /** Use `id` now: for the whole app (every open session and the default for new ones), or this session only. */
  const apply = async (id: string, wide = everywhere) => {
    setPick(id);
    setBusy(true);
    setErr(null);
    try {
      await c.call("cortex.switch", wide ? { sessionId, cortexId: id, everywhere: true } : { sessionId, cortexId: id });
      if (wide) {
        setDflt(id);
        useSettings.setState(s => ({ values: { ...s.values, "code.defaultCortex": id } }));
      }
      setApplied(id);
      useSettings.getState().toast(`Alpha now thinks with ${label(id)} ${wide ? "everywhere" : "in this session"}${fresh ? "" : `, from step ${(mission?.step ?? 0) + 1}`}.`);
    } catch (e) {
      setPick(null);
      setErr(e instanceof Error ? e.message : String(e));
    } finally {
      setBusy(false);
    }
  };
  const changeScope = (v: "everywhere" | "session") => {
    setScope(v);
    if (v === "everywhere" && chosen && chosen !== dflt) void apply(chosen, true);   // widen what is in use now
  };
  const toggleFrontier = async () => {
    const v = !frontier; setFrontier(v);
    await c.call("settings.set", { key: "code.frontier", value: v }).catch(() => {});
    void reload();
  };
  const updated = (r: CortexRef) => {
    setList(l => l.map(x => (x.provider ?? x.id.split(":")[0]) === r.provider ? { ...x, ...r } : x));
    void reload();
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
        <div className="col scroll-y" style={{ gap: 14, padding: "0 26px 10px", overflow: "auto" }} role="radiogroup" aria-label="Cortex">
          {GROUPS.map(([where, title, icon, color, blurb]) => {
            const rows = list.filter(x => x.where === where);
            if (!rows.length) return null;
            return (
              <div key={where} className="col" style={{ gap: 8 }}>
                <span className="row" style={{ gap: 10 }}>
                  <span className="label">{title}</span>
                  <span className="dim" style={{ fontSize: 12 }}>{blurb}</span>
                  {where === "local" && <button type="button" className="btn sm ghost" style={{ marginLeft: "auto" }}
                    onClick={() => { close(); useUi.getState().go({ view: "models", sessionId }); }}><Icon name="box" size={14} /> Run a model on this PC</button>}
                  {where === "frontier" && <label className="row" style={{ marginLeft: "auto", gap: 6, fontSize: 12.5 }}>
                    <input type="checkbox" checked={frontier} onChange={() => void toggleFrontier()} aria-label="Allow frontier cortexes" /> allowed
                  </label>}
                </span>
                {rows.map(x => {
                  const off = x.available === false;
                  const on = chosen === x.id;
                  const tag = fitTag(x);
                  const price = cost(x);
                  const isOpen = open === x.id;
                  const why = x.note ?? (x.where === "local" ? "not running" : "needs an API key");
                  return (
                    <div key={x.id} className="col" style={{ gap: 0 }}>
                      <label className={`cortex-row${on ? " on" : ""}${off ? " off" : ""}`}>
                        <input type="radio" name="cortex" className="sr-only" value={x.id} checked={on} disabled={off || busy} onChange={() => void apply(x.id)} />
                        <span className="radio" aria-hidden>{on && <i />}</span>
                        <span className="ic" style={{ color }}><Icon name={icon} size={17} /></span>
                        <span className="col grow" style={{ gap: 4, minWidth: 0 }}>
                          <span className="row" style={{ minWidth: 0 }}><b style={{ fontWeight: 600, fontSize: 14 }}>{x.label}</b>{x.detail && <span className="mono dim ellipsis" style={{ fontSize: 11.5 }}>{x.detail}</span>}</span>
                          <span className="row wrap" style={{ gap: 6 }}>
                            {x.contextK != null && <span className="cx">{x.contextK}k context</span>}
                            {x.tokPerSec != null && <span className="cx">{x.tokPerSec} tok/s</span>}
                            {x.record && <span className="cx">{x.record}</span>}
                            {tag && <span className={tag.startsWith("fits") ? "tag g" : "tag a"}>{tag}</span>}
                            {price && <span className="cx">{price}</span>}
                            {x.hasKey && <span className="tag g">key saved</span>}
                            {off && <span className="tag a">{why}</span>}
                          </span>
                        </span>
                        <span className="muted" style={{ fontSize: 12, textAlign: "right", maxWidth: 170 }}>{x.id === current ? <span className="tag g">in use{everywhere ? " everywhere" : ""}</span> : off ? null : x.note}</span>
                        <button type="button" className={`btn sm ${off ? "pri" : "ghost"}`} aria-expanded={isOpen}
                          aria-label={`Set up ${x.label}`}
                          onClick={e => { e.preventDefault(); setOpen(isOpen ? null : x.id); }}>
                          <Icon name={off ? "play" : "settings"} size={13} /> {off ? "Set up" : "Configure"}
                        </button>
                      </label>
                      {isOpen && <SetupPanel x={x} onChange={updated} onModels={() => { close(); useUi.getState().go({ view: "models", sessionId }); }} />}
                    </div>
                  );
                })}
              </div>
            );
          })}
          {err && <span className="tag r">{err}</span>}
        </div>
        {!fresh && <div className="row" style={{ padding: "14px 26px", borderTop: "1px solid var(--line)", gap: 12 }}>
          <span className="muted" style={{ fontSize: 13 }}>Use it</span>
          <nav className="seg" aria-label="Use it">
            <button type="button" className={scope === "everywhere" ? "on" : ""} aria-pressed={scope === "everywhere"} onClick={() => changeScope("everywhere")}>Everywhere</button>
            <button type="button" className={scope === "session" ? "on" : ""} aria-pressed={scope === "session"} onClick={() => changeScope("session")}>This session only</button>
          </nav>
          <span className="muted" style={{ fontSize: 12.5, marginLeft: 12 }}>Specialists keep their own routing.</span>
        </div>}
        <div className="row" style={{ padding: "14px 26px 20px", gap: 10 }}>
          <span className="muted" role="status" style={{ fontSize: 13 }}>
            {busy ? "Switching…" : current ? <>Thinking with <b style={{ color: "var(--text)" }}>{label(current)}</b>{everywhere ? " everywhere" : " in this session"}. A pick applies at once.</> : "Pick a cortex; it applies at once."}
          </span>
          <button type="button" className="btn pri" style={{ marginLeft: "auto" }} onClick={close}>Done</button>
        </div>
      </div>
    </>
  );
}

/** How to get one cortex running: steps, its key, its address, its model, and a test call. */
function SetupPanel({ x, onChange, onModels }: { x: CortexRef; onChange: (r: CortexRef) => void; onModels: () => void }) {
  const c = useBackend();
  const provider = x.provider ?? x.id.split(":")[0];
  const [key, setKey] = useState("");
  const [url, setUrl] = useState(x.url ?? "");
  const [model, setModel] = useState(x.model ?? "");
  const [models, setModels] = useState<ProviderModel[]>([]);
  const [filter, setFilter] = useState("");
  const [msg, setMsg] = useState<{ ok: boolean; text: string } | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const local = x.where === "local";

  const act = async (what: string, fn: () => Promise<void>) => {
    setBusy(what); setMsg(null);
    try { await fn(); } catch (e) { setMsg({ ok: false, text: e instanceof Error ? e.message : String(e) }); }
    setBusy(null);
  };
  const saveKey = () => act("key", async () => {
    const r = await c.call("cortex.setKey", { provider, key });
    setKey(""); onChange(r); setMsg({ ok: true, text: "Key saved to this PC's keyring." });
  });
  const saveUrl = () => act("url", async () => { onChange(await c.call("cortex.setUrl", { provider, url })); setMsg({ ok: true, text: "Address saved." }); });
  const saveModel = (m: string) => act("model", async () => {
    setModel(m); onChange(await c.call("cortex.setModel", { provider, model: m })); setMsg({ ok: true, text: `Model set to ${m}.` });
  });
  const list = () => act("list", async () => {
    const r = await c.call("cortex.models", { provider });
    setModels(r.models);
    if (r.error) setMsg({ ok: false, text: r.error });
    else if (!r.models.length) setMsg({ ok: false, text: "The provider listed no models." });
  });
  const test = () => act("test", async () => {
    const r = await c.call("cortex.test", { cortexId: model ? `${provider}:${model}` : x.id });
    setMsg(r.ok ? { ok: true, text: `It answered: "${r.reply || "(empty)"}"` } : { ok: false, text: r.error || "no answer" });
  });

  const shown = (models.length ? models : (x.suggest ?? []).map(id => ({ id, label: id } as ProviderModel)))
    .filter(m => !filter || m.id.toLowerCase().includes(filter.toLowerCase()) || m.label.toLowerCase().includes(filter.toLowerCase()))
    .slice(0, 80);

  return (
    <div className="cortex-setup col" style={{ gap: 12 }}>
      {!!x.setup?.length && <ol className="steps">{x.setup.map((s, i) => <li key={i}>{s}</li>)}</ol>}
      {x.action === "models" && <button type="button" className="btn sm pri" style={{ alignSelf: "flex-start" }} onClick={onModels}>
        <Icon name="box" size={14} /> Open Models to load a GGUF</button>}
      {x.needsKey && (
        <div className="col" style={{ gap: 6 }}>
          <span className="label">API key {x.hasKey && <span className="tag g" style={{ marginLeft: 6 }}>saved</span>}</span>
          <div className="row" style={{ gap: 8 }}>
            <input type="password" className="field grow" autoComplete="off" spellCheck={false} value={key}
              placeholder={x.hasKey ? "Paste a new key to replace the saved one" : `Paste your key${x.keyHint ? ` (${x.keyHint})` : ""}`}
              aria-label={`${x.label} API key`} onChange={e => setKey(e.target.value)} />
            <button type="button" className="btn sm pri" disabled={!key.trim() || busy === "key"} onClick={() => void saveKey()}>Save key</button>
            {x.keyUrl && <button type="button" className="btn sm ghost" onClick={() => void openUrl(x.keyUrl!)}><Icon name="globe" size={13} /> Get a key</button>}
          </div>
          <span className="dim" style={{ fontSize: 11.5 }}>Kept in Windows Credential Manager on this PC. Never written to a file or sent anywhere but {x.label}.</span>
        </div>
      )}
      {local && x.action !== "models" && (
        <div className="col" style={{ gap: 6 }}>
          <span className="label">Server address</span>
          <div className="row" style={{ gap: 8 }}>
            <input className="field grow mono" value={url} onChange={e => setUrl(e.target.value)} aria-label={`${x.label} address`} />
            <button type="button" className="btn sm" disabled={busy === "url"} onClick={() => void saveUrl()}>Save</button>
            {x.keyUrl && <button type="button" className="btn sm ghost" onClick={() => void openUrl(x.keyUrl!)}><Icon name="globe" size={13} /> Download</button>}
          </div>
        </div>
      )}
      {x.action !== "models" && (
        <div className="col" style={{ gap: 6 }}>
          <span className="label">Model {model && <span className="mono dim" style={{ marginLeft: 6, textTransform: "none" }}>{model}</span>}</span>
          <div className="row" style={{ gap: 8 }}>
            <input className="field grow mono" value={filter} placeholder="Type a model id, or filter the list"
              aria-label={`${x.label} model`} onChange={e => setFilter(e.target.value)}
              onKeyDown={e => { if (e.key === "Enter" && filter.trim()) void saveModel(filter.trim()); }} />
            <button type="button" className="btn sm" disabled={!filter.trim() || busy === "model"} onClick={() => void saveModel(filter.trim())}>Use</button>
            <button type="button" className="btn sm ghost" disabled={busy === "list"} onClick={() => void list()}>
              <Icon name="layers" size={13} /> {busy === "list" ? "Asking…" : "List its models"}</button>
          </div>
          {!!shown.length && <div className="model-pick scroll-y">
            {shown.map(m => (
              <button type="button" key={m.id} className={`model-opt${m.id === model ? " on" : ""}`} onClick={() => void saveModel(m.id)}>
                <span className="mono ellipsis">{m.id}</span>
                <span className="dim" style={{ fontSize: 11 }}>
                  {m.contextK ? `${m.contextK}k` : ""}{m.costPerMTok != null ? ` · $${m.costPerMTok}/M` : ""}{m.tools === false ? " · no tools" : ""}
                </span>
              </button>
            ))}
          </div>}
        </div>
      )}
      <div className="row" style={{ gap: 8 }}>
        <button type="button" className="btn sm" disabled={busy === "test" || (x.needsKey && !x.hasKey)} onClick={() => void test()}>
          <Icon name="play" size={13} /> {busy === "test" ? "Testing…" : "Test it"}</button>
        {msg && <span className={msg.ok ? "tag g" : "tag r"} style={{ whiteSpace: "normal" }}>{msg.text}</span>}
      </div>
    </div>
  );
}
