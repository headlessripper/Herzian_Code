import { useTick } from "@/lib/refresh";
import { useAutosave, usePersisted } from "@/lib/persist";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { EngineKind, GpuStatus, HfCard, HfFile, HfRepo, HfSort, LocalModel, ModelDownload, ModelsOverview, RouterRoleStatus, RouterStatus, RunEstimate, RunSettings, RunStatus, EngineRow } from "@/contract/types";
import { Icon, type IconName } from "@/lib/icons";
import { Markdown } from "@/lib/markdown";
import { openUrl, pickFolder } from "@/native/tauri";
import { useUi } from "@/store/ui";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { CanvasFrame } from "./CanvasFrame";

const TABS = ["My models", "Runtime", "Discover", "Routing", "Server log"] as const;
type Tab = (typeof TABS)[number];
const CACHE = ["f16", "bf16", "q8_0", "q5_1", "q5_0", "q4_1", "q4_0", "iq4_nl", "f32"];
const CTX = [2048, 4096, 8192, 16384, 32768, 65536, 131072, 262144];
const LOG_POLL_MS = 1000;

export const gb = (mb: number) => (mb >= 1024 ? `${(mb / 1024).toFixed(1)} GB` : `${Math.round(mb)} MB`);
const k = (n: number) => (n >= 1024 ? `${Math.round(n / 1024)}k` : String(n));

/** Where a run of this size lands on this computer: all on the GPU, split with system memory, or the CPU alone. */
export function fit(totalMb: number, vramMb: number): { tone: "g" | "a" | "r"; text: string } {
  if (!vramMb) return { tone: "a", text: "CPU only" };
  if (totalMb <= vramMb - 400) return { tone: "g", text: "Fits in GPU" };
  if (totalMb <= vramMb * 1.6) return { tone: "a", text: "Partly on GPU" };
  return { tone: "r", text: "Mostly in system memory" };
}

function StatusPill({ st }: { st: RunStatus }) {
  const name = st.name?.replace(/\.gguf$/i, "");
  const [dot, text] = st.state === "running" ? ["run", `Running ${name} · :${st.port}`]
    : st.state === "loading" ? ["wait", `Loading ${name} ${Math.round((st.progress ?? 0) * 100)}%`]
    : st.state === "error" ? ["fail", "Failed to load"] : st.state === "stopping" ? ["wait", "Stopping…"] : ["", "No model running"];
  return (
    <span className="pill" role="status" aria-label={text} title={text} style={{ fontSize: 12.5, maxWidth: 280, minWidth: 0 }}>
      <span className={dot ? `dot ${dot}` : "dot"} /><span style={{ overflow: "hidden", textOverflow: "ellipsis", whiteSpace: "nowrap" }}>{text}</span>
    </span>
  );
}

/** Models: Alpha's own model runner. The models on this computer, how each runs, Hugging Face, and the server's log. */
export function ModelsCanvas({ sessionId }: { sessionId: string }) {
  const c = useBackend();
  const [o, setO] = useState<ModelsOverview | null>(null);
  const [tab, setTab] = usePersisted<Tab>("models.tab", "My models", t => (TABS as readonly string[]).includes(t));
  const [sel, setSel] = usePersisted<string | null>("models.selected", null);
  const [err, setErr] = useState<string | null>(null);
  const [del, setDel] = useState<LocalModel | null>(null);
  const load = useCallback(() => void c.call("models.list", {}).then(setO).catch(e => setErr(String(e?.message ?? e))), [c]);
  const tick = useTick();
  useEffect(load, [load, tick]);
  useEffect(() => c.onEvent(e => {
    if (e.type === "models.status") setO(x => (x ? { ...x, status: e.status } : x));
    if (e.type === "models.engine") {
      setO(x => (x ? { ...x, engine: { ...x.engine, update: e.progress } } : x));
      if (e.progress.state === "done") load();
    }
    if (e.type === "models.download") {
      setO(x => (x ? { ...x, downloads: [...x.downloads.filter(d => d.id !== e.download.id), e.download] } : x));
      if (e.download.state === "done") load();
    }
  }), [c, load]);

  const act = async (f: () => Promise<unknown>) => {
    setErr(null);
    try { await f(); } catch (e) { setErr(e instanceof Error ? e.message : String(e)); }
  };
  const st = o?.status ?? { state: "stopped", autostart: false };
  const vram = o?.gpus.reduce((m, g) => Math.max(m, g.vramMb), 0) ?? 0;
  const models = o?.models ?? [];
  const selected = models.find(m => m.path === sel) ?? models.find(m => m.path === st.model) ?? models[0];
  const start = (m: LocalModel, settings?: Partial<RunSettings>) => act(() => c.call("models.start", { path: m.path, settings }).then(s => setO(x => (x ? { ...x, status: s } : x))));
  const stop = () => act(() => c.call("models.stop", {}).then(s => setO(x => (x ? { ...x, status: s } : x))));

  const inspector = selected
    ? <RunForm key={selected.path} m={selected} st={st} vram={vram} onStart={s => void start(selected, s)} onStop={() => void stop()}
        onSaved={load} onDelete={selected.own ? () => setDel(selected) : undefined} />
    : <div className="placeholder">No model yet. Find one in Discover, or add a folder that holds GGUF files.</div>;

  return (
    <CanvasFrame title="Models" sessionId={sessionId} tabs={TABS} tab={tab} onTab={setTab} inspector={inspector} selection={sel}
      live={<StatusPill st={st} />}>
      <div className="board models-board" style={{ overflow: "auto" }}>
        {err && <div className="tag r" role="alert" style={{ margin: "16px 28px 0" }}>{err}</div>}
        {tab === "My models" && o && (
          <div className="col models-col">
            <Engine o={o} vram={vram} onStop={() => void stop()} onAutostart={on => void act(() => c.call("models.autostart", { on }).then(load))}
              onRuntimes={() => setTab("Runtime")} />
            {models.length === 0 && (
              <div className="mdl-empty">
                <Icon name="box" size={22} />
                <b>No models on this computer yet</b>
                <span className="muted">Download one from Hugging Face, or point Herzian Code at a folder of GGUF files (LM Studio's folder is found on its own).</span>
                <button type="button" className="btn pri sm" onClick={() => setTab("Discover")}><Icon name="search" size={14} /> Discover models</button>
              </div>
            )}
            <div className="mdl-list" role="list" aria-label="Models on this computer">
              {models.map(m => {
                const running = st.model === m.path && (st.state === "running" || st.state === "loading");
                const est = m.sizeMb + Math.round(m.kvMbPer1k * (m.settings.context || m.trainedContext) / 1024);
                const f = fit(est, vram);
                return (
                  <div key={m.path} role="listitem" className={`mdl${m === selected ? " on" : ""}${running ? " live" : ""}`}
                    onClick={() => setSel(m.path)}>
                    <span className="mdl-ic"><Icon name="box" size={18} /></span>
                    <span className="col grow" style={{ gap: 4, minWidth: 0 }}>
                      <span className="row" style={{ gap: 8 }}>
                        <b className="mdl-name">{m.name}</b>
                        {m.params && <span className="cx">{m.params}</span>}
                        {m.quant && <span className="cx">{m.quant}</span>}
                        {m.vision && <span className="tag g" title={m.mmproj ? `image encoder: ${m.mmproj}` : undefined}>vision</span>}
                        {m.visionMissing && (
                          <button type="button" className="tag a" title="A vision model without its image encoder (mmproj): it cannot see images until it has one."
                            onClick={e => { e.stopPropagation(); void act(() => c.call("models.vision", { path: m.path }).then(r => { if (!r.ok) setErr(r.note); load(); })); }}>
                            <Icon name="download" size={12} /> get image encoder
                          </button>
                        )}
                        {running && st.mmproj && st.vision === false && <span className="tag r" title={`The image encoder loaded but the model could not describe a test image: ${st.visionCheck ?? ""}`}>image check failed</span>}
                        {running && st.mmproj && st.vision === true && <span className="tag g" title={st.visionCheck}>sees images</span>}
                        {running && st.engine && <span className="cx" title={st.enginePath}>on {st.engine.toUpperCase()}</span>}
                      </span>
                      <span className="mono dim mdl-file" title={m.path}>{m.file}</span>
                      <span className="row wrap" style={{ gap: 6 }}>
                        <span className="cx">{gb(m.sizeMb)}</span>
                        {m.arch && <span className="cx">{m.arch}</span>}
                        {m.trainedContext > 0 && <span className="cx">{k(m.trainedContext)} trained context</span>}
                        <span className={`tag ${f.tone}`}>{f.text} at {k(m.settings.context || m.trainedContext)}</span>
                      </span>
                    </span>
                    {running
                      ? <button type="button" className="btn sm" aria-label={`Eject ${m.name}`} onClick={e => { e.stopPropagation(); void stop(); }}><Icon name="stop" size={14} /> Eject</button>
                      : <button type="button" className="btn sm pri" aria-label={`Load ${m.name}`} disabled={!o.engine.found} onClick={e => { e.stopPropagation(); void start(m); }}><Icon name="play" size={14} /> Load</button>}
                  </div>
                );
              })}
            </div>
            <Folders o={o} onChange={load} act={act} />
          </div>
        )}
        {tab === "Discover" && <Discover vram={vram} downloads={o?.downloads ?? []} act={act} onLocal={() => { setTab("My models"); load(); }} />}
        {tab === "Runtime" && o && (
          <div className="col models-col">
            <Runtimes o={o} onUpdate={kind => void act(() => c.call("models.engineUpdate", { kind }).then(r => { if (!r.ok && r.note) setErr(r.note); load(); }))} />
          </div>
        )}
        {tab === "Routing" && <Routing />}
        {tab === "Server log" && <ServerLog st={st} />}
      </div>
      {del && (
        <Confirm title={`Delete ${del.name}?`} confirmLabel="Delete" onCancel={() => setDel(null)}
          onConfirm={() => { const m = del; setDel(null); void act(() => c.call("models.delete", { path: m.path }).then(load)); }}
          body={<>This removes <b>{del.file}</b> ({gb(del.sizeMb)}) from this computer. It cannot be undone; you can download it again.</>} />
      )}
    </CanvasFrame>
  );
}

function Engine({ o, vram, onStop, onAutostart, onRuntimes }: { o: ModelsOverview; vram: number; onStop: () => void; onAutostart: (on: boolean) => void; onRuntimes: () => void }) {
  const g = o.gpus[0];
  const st = o.status;
  const e = o.engine;
  const busy = !!e.update && ["checking", "downloading", "unpacking"].includes(e.update.state);
  const active = e.engines?.find(r => r.active);
  return (
    <div className="mdl-engine">
      <div className="col" style={{ gap: 4, minWidth: 0 }}>
        <span className="label">Runtime</span>
        {e.found
          ? <span className="row wrap" style={{ gap: 8 }}><b>llama.cpp</b><span className="cx" title={e.path}>{active?.build ? `b${active.build}` : e.version || "llama-server"}</span><span className="tag g">{e.backend.toUpperCase()}</span>
              {e.pref === "auto" || !e.pref ? <span className="muted" style={{ fontSize: 12 }}>switches automatically</span> : null}</span>
          : <span className="tag a">{busy ? "Installing llama.cpp…" : "No llama.cpp runtime yet"}</span>}
        <span className="row" style={{ gap: 8 }}>
          <button type="button" className={`btn sm${e.updateAvailable || !e.found ? " pri" : ""}`} onClick={onRuntimes}>
            <Icon name="cpu" size={13} /> {e.updateAvailable ? "Update available · Runtimes" : "Manage runtimes"}
          </button>
          {busy && <span className="muted" style={{ fontSize: 12 }}>{e.update?.state === "downloading" ? `${e.update.doneMb ?? 0} of ${e.update.totalMb ?? "?"} MB` : `${e.update?.state}…`}</span>}
        </span>
      </div>
      <div className="col" style={{ gap: 6, flex: 1, minWidth: 180 }}>
        <span className="label">{g ? g.name : "No NVIDIA GPU found"}</span>
        {g ? (
          <>
            <div className="bar" aria-label={`GPU memory ${gb(g.usedMb)} of ${gb(vram)}`}><i style={{ width: `${Math.min(100, Math.round((g.usedMb / Math.max(1, vram)) * 100))}%` }} /></div>
            <span className="muted" style={{ fontSize: 12 }}>{gb(g.usedMb)} of {gb(vram)} GPU memory in use{o.memory.totalMb ? ` · ${gb(o.memory.totalMb)} system memory` : ""}</span>
          </>
        ) : <span className="muted" style={{ fontSize: 12 }}>Models run on the CPU{o.memory.totalMb ? ` with ${gb(o.memory.totalMb)} of system memory` : ""}.</span>}
      </div>
      <div className="col" style={{ gap: 6, alignItems: "flex-end" }}>
        {st.state === "running" || st.state === "loading"
          ? <button type="button" className="btn sm" onClick={onStop}><Icon name="stop" size={14} /> Stop the model</button>
          : st.state === "error" ? <span className="tag r" title={st.error}>{st.error?.slice(0, 80) || "the model failed to load"}</span> : null}
        <label className="row mdl-toggle">
          <input type="checkbox" checked={!!st.autostart} onChange={e => onAutostart(e.target.checked)} />
          <span>Load the last model when Herzian Code opens</span>
        </label>
      </div>
    </div>
  );
}

function Folders({ o, onChange, act }: { o: ModelsOverview; onChange: () => void; act: (f: () => Promise<unknown>) => Promise<void> }) {
  const c = useBackend();
  const [path, setPath] = useState("");
  const add = (p: string) => act(() => c.call("models.folder", { path: p, add: true }).then(() => { setPath(""); onChange(); }));
  return (
    <div className="col" style={{ gap: 8 }}>
      <span className="label">Model folders</span>
      <div className="list">
        {o.folders.map(f => (
          <div key={f.path} className="li" style={{ alignItems: "center" }}>
            <Icon name="folder" size={15} style={{ color: f.exists ? "var(--text-2)" : "var(--text-4)" }} />
            <div className="t" style={{ minWidth: 0 }}>
              <div className="mono" style={{ fontSize: 12, overflow: "hidden", textOverflow: "ellipsis" }} title={f.path}>{f.path}</div>
              <div>{f.own ? "downloads go here" : f.builtin ? (f.exists ? "found on this computer" : "not on this computer") : "added by you"}</div>
            </div>
            {!f.builtin && <button type="button" className="ib sm" aria-label={`Remove folder ${f.path}`} onClick={() => void act(() => c.call("models.folder", { path: f.path, add: false }).then(onChange))}><Icon name="x" size={14} /></button>}
          </div>
        ))}
      </div>
      <form className="row" style={{ gap: 8 }} onSubmit={e => { e.preventDefault(); if (path.trim()) void add(path.trim()); }}>
        <input className="field grow" aria-label="Folder of GGUF models" placeholder="Add a folder of GGUF models, e.g. D:\models" value={path} onChange={e => setPath(e.target.value)} />
        <button type="button" className="btn sm" onClick={() => void pickFolder().then(p => { if (p) void add(p); })}><Icon name="folder" size={14} /> Browse</button>
        <button type="submit" className="btn sm" disabled={!path.trim()}>Add</button>
      </form>
    </div>
  );
}

function Num({ label, value, onChange, min = 0, max, hint, step }: { label: string; value: number; onChange: (n: number) => void; min?: number; max?: number; hint?: string; step?: number }) {
  return (
    <label className="rf">
      <span className="rf-l">{label}{hint && <span className="dim"> · {hint}</span>}</span>
      <input className="field" type="number" aria-label={label} value={value} min={min} max={max} step={step}
        onChange={e => onChange(e.target.value === "" ? 0 : Number(e.target.value))} />
    </label>
  );
}

/** A number that may be left blank (then the model's own default applies). */
function Opt({ label, value, onChange, step, hint }: { label: string; value: number | null | undefined; onChange: (n: number | null) => void; step?: number; hint?: string }) {
  return (
    <label className="rf">
      <span className="rf-l">{label}{hint && <span className="dim"> · {hint}</span>}</span>
      <input className="field" type="number" aria-label={label} step={step} placeholder="model default" value={value ?? ""}
        onChange={e => onChange(e.target.value === "" ? null : Number(e.target.value))} />
    </label>
  );
}

function Pick<T extends string>({ label, value, options, onChange, hint }: { label: string; value: T; options: readonly (T | [T, string])[]; onChange: (v: T) => void; hint?: string }) {
  return (
    <label className="rf">
      <span className="rf-l">{label}{hint && <span className="dim"> · {hint}</span>}</span>
      <select className="field" aria-label={label} value={value} onChange={e => onChange(e.target.value as T)}>
        {options.map(o => (Array.isArray(o) ? <option key={o[0]} value={o[0]}>{o[1]}</option> : <option key={o} value={o}>{o}</option>))}
      </select>
    </label>
  );
}

/** The inspector: how one model runs (every llama-server knob that matters), what that costs in memory, and Load. */
function RunForm({ m, st, vram, onStart, onStop, onSaved, onDelete }: {
  m: LocalModel; st: RunStatus; vram: number; onStart: (s: RunSettings) => void; onStop: () => void; onSaved: () => void; onDelete?: () => void;
}) {
  const c = useBackend();
  const [s, setS] = useState<RunSettings>(m.settings);
  const [est, setEst] = useState<RunEstimate | null>(null);
  const [saved, setSaved] = useState<string | null>(null);
  const [more, setMore] = useState(false);
  const set = <K extends keyof RunSettings>(key: K, v: RunSettings[K]) => { setS(x => ({ ...x, [key]: v })); setSaved(null); };
  useEffect(() => {
    const t = setTimeout(() => void c.call("models.estimate", { path: m.path, settings: s }).then(setEst).catch(() => setEst(null)), 150);
    return () => clearTimeout(t);
  }, [c, m.path, s]);
  const running = st.model === m.path && (st.state === "running" || st.state === "loading");
  // Saved as you change it: a model always runs as it was last set.
  useAutosave(s, x => void c.call("models.settings", { path: m.path, patch: x })
    .then(() => { setSaved("Saved"); onSaved(); }, e => setSaved(e instanceof Error ? e.message : String(e))), 600);
  const reset = async () => { const d = await c.call("models.settings", { path: m.path, reset: true }); setS(d); setSaved("Back to defaults"); onSaved(); };
  const f = est ? fit(est.totalMb, vram) : null;
  const ctxOpts = useMemo(() => CTX.filter(x => !m.trainedContext || x <= m.trainedContext), [m.trainedContext]);
  const gpuMode = s.gpuLayers === "auto" || s.gpuLayers === "all" ? s.gpuLayers : "n";
  return (
    <>
      <div className="col" style={{ gap: 6 }}>
        <span className="label">Run settings</span>
        <b style={{ fontSize: 17, fontWeight: 600, overflowWrap: "anywhere" }}>{m.name}</b>
        <span className="muted" style={{ fontSize: 12.5 }}>{[m.params, m.quant, gb(m.sizeMb), m.layers ? `${m.layers} layers` : ""].filter(Boolean).join(" · ")}</span>
      </div>
      {est && (
        <div className="mdl-est" aria-label="Memory estimate">
          <div className="row" style={{ justifyContent: "space-between" }}><span>Weights</span><b>{gb(est.weightsMb)}</b></div>
          <div className="row" style={{ justifyContent: "space-between" }}><span>KV cache at {k(s.context || m.trainedContext)}</span><b>{gb(est.kvMb)}</b></div>
          <div className="row" style={{ justifyContent: "space-between" }}><span>About</span><b>{gb(est.totalMb)}</b></div>
          {f && <span className={`tag ${f.tone}`}>{f.text}{vram ? ` (${gb(vram)} GPU)` : ""}</span>}
        </div>
      )}
      <div className="rf-grid">
        <label className="rf wide">
          <span className="rf-l">Context length<span className="dim"> · tokens Alpha can hold at once{m.trainedContext ? `, up to ${k(m.trainedContext)}` : ""}</span></span>
          <div className="row" style={{ gap: 8 }}>
            <input type="range" aria-label="Context length slider" min={0} max={ctxOpts.length - 1} step={1} style={{ flex: 1 }}
              value={Math.max(0, ctxOpts.findIndex(x => x >= s.context))} onChange={e => set("context", ctxOpts[Number(e.target.value)])} />
            <input className="field" type="number" aria-label="Context length" style={{ width: 96 }} value={s.context} min={0} max={m.trainedContext || undefined}
              onChange={e => set("context", Number(e.target.value) || 0)} />
          </div>
        </label>
        <Pick label="GPU offload" value={gpuMode as "auto" | "all" | "n"} hint="layers on the GPU"
          options={[["auto", "Auto (fit to memory)"], ["all", "All layers"], ["n", "A number of layers"]]}
          onChange={v => set("gpuLayers", v === "n" ? String(m.layers ? Math.floor(m.layers / 2) : 16) : v)} />
        {gpuMode === "n" && <Num label="Layers on GPU" value={Number(s.gpuLayers)} max={m.layers || undefined} hint={m.layers ? `of ${m.layers}` : undefined} onChange={n => set("gpuLayers", String(n))} />}
        <Pick label="Flash attention" value={s.flashAttn} options={["auto", "on", "off"] as const} onChange={v => set("flashAttn", v)} />
        <Pick label="KV cache (K)" value={s.cacheK} options={CACHE} onChange={v => set("cacheK", v)} hint="q8_0 halves it" />
        <Pick label="KV cache (V)" value={s.cacheV} options={CACHE} onChange={v => set("cacheV", v)} />
        <label className="rf">
          <span className="rf-l">Temperature<span className="dim"> · blank: Alpha sets it</span></span>
          <input className="field" type="number" aria-label="Temperature" step={0.05} min={0} max={2} placeholder="Alpha sets it" value={s.temperature ?? ""}
            onChange={e => set("temperature", e.target.value === "" ? null : Number(e.target.value))} />
        </label>
      </div>
      <button type="button" className="btn sm ghost" aria-expanded={more} onClick={() => setMore(x => !x)} style={{ alignSelf: "flex-start" }}>
        <Icon name={more ? "up" : "down"} size={14} /> {more ? "Fewer settings" : "More settings"}
      </button>
      {more && (
        <div className="rf-grid">
          <Num label="CPU threads" value={s.threads} hint="0 = all cores" onChange={n => set("threads", n)} />
          <Num label="Parallel requests" value={s.parallel} min={1} onChange={n => set("parallel", Math.max(1, n))} />
          <Num label="Batch size" value={s.batch} min={1} onChange={n => set("batch", n)} />
          <Num label="Micro batch" value={s.ubatch} min={1} onChange={n => set("ubatch", n)} />
          <Num label="Port" value={s.port} min={1} max={65535} onChange={n => set("port", n)} />
          <Pick label="Load mode" value={s.loadMode} options={[["auto", "Auto"], ["mmap", "Memory-map"], ["mlock", "Lock in RAM"], ["mmap+mlock", "Memory-map + lock"], ["none", "Plain read"]] as const} onChange={v => set("loadMode", v)} />
          <Pick label="Thinking" value={s.reasoning} options={[["model", "As the model's family needs"], ["deepseek", "Separate the thinking"], ["auto", "Model default"], ["none", "Leave it in the reply"]] as const} onChange={v => set("reasoning", v)} />
          <label className="rf">
            <span className="rf-l">Chat template<span className="dim"> · auto: Herzian picks and checks it</span></span>
            <input className="field mono" aria-label="Chat template" list="chat-templates" placeholder="auto" value={s.template ?? "auto"}
              onChange={e => set("template", e.target.value || "auto")} />
            <datalist id="chat-templates">
              {["auto", "embedded", "chatml", "llama3", "mistral-v7", "gemma", "phi4", "chatglm4", "granite", "deepseek3"].map(t => <option key={t} value={t} />)}
            </datalist>
          </label>
          {m.experts > 0 && <Num label="MoE layers on CPU" value={s.cpuMoe ?? 0} max={m.layers || undefined}
            hint="keeps experts in RAM so big MoE models fit the GPU" onChange={n => set("cpuMoe", Math.max(0, n))} />}
          <Opt label="Top-k" value={s.topK} step={1} onChange={v => set("topK", v)} />
          <Opt label="Top-p" value={s.topP} step={0.05} onChange={v => set("topP", v)} />
          <Opt label="Min-p" value={s.minP} step={0.01} onChange={v => set("minP", v)} />
          <Opt label="Repeat penalty" value={s.repeatPenalty} step={0.05} onChange={v => set("repeatPenalty", v)} />
          <Opt label="Seed" value={s.seed} step={1} onChange={v => set("seed", v)} />
          <Opt label="RoPE context stretch" value={s.ropeScale} step={0.5} hint="2 = twice the trained context (YaRN)" onChange={v => set("ropeScale", v)} />
          <label className="row mdl-toggle rf"><input type="checkbox" checked={s.kvOffload !== false} onChange={e => set("kvOffload", e.target.checked)} /><span>KV cache on the GPU</span></label>
          <label className="row mdl-toggle rf"><input type="checkbox" checked={s.fit} onChange={e => set("fit", e.target.checked)} /><span>Fit unset options to memory</span></label>
          {m.vision && <label className="row mdl-toggle rf"><input type="checkbox" checked={s.vision} onChange={e => set("vision", e.target.checked)} /><span>Load the vision projector</span></label>}
          <label className="rf wide">
            <span className="rf-l">Extra llama-server arguments</span>
            <input className="field mono" aria-label="Extra llama-server arguments" placeholder="--top-k 40 --min-p 0.05" value={s.extra} onChange={e => set("extra", e.target.value)} />
          </label>
        </div>
      )}
      <div className="row wrap" style={{ gap: 8 }}>
        {running
          ? <>
              <button type="button" className="btn sm pri" onClick={() => onStart(s)}><Icon name="refresh" size={14} /> Reload with these</button>
              <button type="button" className="btn sm" onClick={onStop}><Icon name="stop" size={14} /> Eject</button>
            </>
          : <button type="button" className="btn sm pri" onClick={() => onStart(s)}><Icon name="play" size={14} /> Load model</button>}
        <button type="button" className="btn sm ghost" onClick={() => void reset()}>Reset</button>
        {onDelete && <button type="button" className="btn sm ghost" style={{ marginLeft: "auto", color: "var(--bad)" }} onClick={onDelete}><Icon name="trash" size={14} /> Delete</button>}
      </div>
      {saved && <span className="muted" role="status" style={{ fontSize: 12 }}>{saved}</span>}
      {st.state === "error" && st.model === m.path && <span className="tag r" role="alert" style={{ whiteSpace: "normal" }}>{st.error}</span>}
    </>
  );
}

const SORTS: [HfSort, string][] = [["trending", "Trending"], ["downloads", "Most downloaded"], ["likes", "Most liked"], ["newest", "Newest"]];
const count = (n: number) => (n >= 1e6 ? `${(n / 1e6).toFixed(1)}M` : n >= 1e3 ? `${Math.round(n / 1e3)}k` : String(n));
export const eta = (s?: number | null) => (s == null ? "" : s < 60 ? `${s}s left` : s < 3600 ? `${Math.round(s / 60)} min left` : `${(s / 3600).toFixed(1)} h left`);

/** The person's Hugging Face token: kept in the OS credential store, opens gated models and lifts rate limits. */
function HfToken() {
  const c = useBackend();
  const [has, setHas] = useState<boolean | null>(null);
  const [v, setV] = useState("");
  const [open, setOpen] = useState(false);
  const tick = useTick();
  useEffect(() => { void c.call("settings.get", {}).then(x => setHas(!!x["hasKey.huggingface"])).catch(() => setHas(false)); }, [c, tick]);
  const save = (value: string) => void c.call("settings.set", { key: "apiKey.huggingface", value }).then(() => { setHas(!!value); setV(""); setOpen(false); }).catch(() => {});
  if (has && !open) return (
    <span className="row" style={{ gap: 8 }}>
      <span className="tag g" role="status" aria-label="Hugging Face token connected"><Icon name="check" size={12} /> Hugging Face token</span>
      <button type="button" className="btn sm ghost" onClick={() => save("")}>Remove</button>
    </span>
  );
  if (!open) return <button type="button" className="btn sm ghost" onClick={() => setOpen(true)}>Add Hugging Face token</button>;
  return (
    <form className="row" style={{ gap: 6 }} onSubmit={e => { e.preventDefault(); if (v.trim()) save(v.trim()); }}>
      <input className="field" type="password" aria-label="Hugging Face token" placeholder="hf_… (read access is enough)" value={v} onChange={e => setV(e.target.value)} style={{ width: 230 }} autoFocus />
      <button type="submit" className="btn sm pri" disabled={!v.trim()}>Save</button>
      <button type="button" className="btn sm ghost" onClick={() => setOpen(false)}>Cancel</button>
    </form>
  );
}

/** Discover: Alpha's model store. Browse Hugging Face by what's trending, popular, loved or new, as a grid of cards; open one
 * for its details in an overlay: the model card on the left, every quantization (the one that fits this GPU marked) on the
 * right. Downloads go through the bubble's download manager, with pause, resume, auto-reconnect and a checksum. */
function Discover({ vram, downloads, act, onLocal }: { vram: number; downloads: ModelDownload[]; act: (f: () => Promise<unknown>) => Promise<void>; onLocal: () => void }) {
  const c = useBackend();
  const [q, setQ] = usePersisted("models.query", "");
  const [sort, setSort] = usePersisted<HfSort>("models.sort", "trending", x => SORTS.some(([k]) => k === x));
  const [vision, setVision] = usePersisted("models.vision", false);
  const [fits, setFits] = usePersisted("models.fits", false);
  const [repos, setRepos] = useState<HfRepo[] | null>(null);
  const [repo, setRepo] = usePersisted<string | null>("models.repo", null);
  const [busy, setBusy] = useState(false);
  const run = (query: string) => {
    setBusy(true);
    void act(() => c.call("models.search", { query, sort, vision }).then(setRepos)).finally(() => setBusy(false));
  };
  useEffect(() => { run(q.trim()); }, [sort, vision]);   // eslint-disable-line react-hooks/exhaustive-deps
  const active = downloads.filter(d => d.state === "running" || d.state === "paused" || d.state === "verifying").length;
  return (
    <div className="col models-col mdl-store">
      <form className="row" style={{ gap: 8 }} onSubmit={e => { e.preventDefault(); run(q.trim()); }}>
        <span className="field row grow" style={{ gap: 8, alignItems: "center" }}>
          <Icon name="search" size={15} />
          <input aria-label="Search Hugging Face" placeholder="Search Hugging Face for GGUF models: qwen, llama, gemma, coder…" value={q} onChange={e => setQ(e.target.value)}
            style={{ border: 0, outline: 0, background: "transparent", color: "inherit", font: "inherit", flex: 1 }} />
        </span>
        <button type="submit" className="btn sm pri" aria-label="Search" disabled={busy}>{busy ? "Searching…" : "Search"}</button>
      </form>
      <div className="row wrap" style={{ gap: 6, alignItems: "center" }}>
        <span role="tablist" aria-label="Sort models" className="row wrap" style={{ gap: 6 }}>
          {SORTS.map(([k, label]) => (
            <button key={k} type="button" role="tab" aria-selected={sort === k} className={`btn sm${sort === k ? " pri" : " ghost"}`} onClick={() => setSort(k)}>{label}</button>
          ))}
        </span>
        <button type="button" aria-pressed={vision} className={`btn sm${vision ? " pri" : " ghost"}`} onClick={() => setVision(!vision)}>Sees images</button>
        <button type="button" aria-pressed={fits} className={`btn sm${fits ? " pri" : " ghost"}`} onClick={() => setFits(!fits)} disabled={!vram}>Fits my GPU</button>
        <span className="grow" />
        {active > 0 && (
          <button type="button" className="btn sm ghost" onClick={() => useUi.getState().set({ panel: "downloads" })}>
            <Icon name="download" size={14} /> {active} downloading
          </button>
        )}
        <HfToken />
      </div>
      <div className="mdl-grid" role="list" aria-label="Hugging Face models">
        {repos == null && <div className="muted" style={{ fontSize: 13 }}>Reading Hugging Face…</div>}
        {repos?.length === 0 && <div className="muted">No GGUF models match.</div>}
        {repos?.map(r => {
          const [org, name] = r.repo.split("/");
          return (
            <button key={r.repo} role="listitem" type="button" className={`mdl-repo${repo === r.repo ? " on" : ""}`} onClick={() => setRepo(r.repo)}>
              <span className="row" style={{ gap: 8, width: "100%", alignItems: "flex-start" }}>
                <span className="mdl-avatar" aria-hidden>{(name ?? org).slice(0, 1).toUpperCase()}</span>
                <span className="col grow" style={{ gap: 2, minWidth: 0 }}>
                  <b className="mdl-repo-name">{name}</b>
                  <span className="dim mono" style={{ fontSize: 11.5 }}>{org}</span>
                </span>
                {r.params && <span className="cx">{r.params}</span>}
              </span>
              <span className="row wrap" style={{ gap: 6 }}>
                {r.vision && <span className="tag g">vision</span>}
                {r.gated && <span className="tag a">gated</span>}
                {r.task && !r.vision && <span className="cx">{r.task}</span>}
              </span>
              <span className="muted mdl-repo-stats">↓ {count(r.downloads)} · ♥ {count(r.likes)}{r.updated ? ` · ${r.updated.slice(0, 10)}` : ""}</span>
            </button>
          );
        })}
      </div>
      {repo && <ModelDetail repo={repo} vram={vram} fits={fits} downloads={downloads} act={act} onClose={() => setRepo(null)}
        onLocal={() => { setRepo(null); onLocal(); }} />}
    </div>
  );
}

/** One Hugging Face model, in its own overlay: the rendered model card on the left, its builds to download on the right. */
function ModelDetail({ repo, vram, fits, downloads, act, onClose, onLocal }: {
  repo: string; vram: number; fits: boolean; downloads: ModelDownload[]; act: (f: () => Promise<unknown>) => Promise<void>;
  onClose: () => void; onLocal: () => void;
}) {
  const c = useBackend();
  const [card, setCard] = useState<HfCard | null>(null);
  const [cardErr, setCardErr] = useState(false);
  const [files, setFiles] = useState<HfFile[] | null>(null);
  useEffect(() => {
    setCard(null); setFiles(null); setCardErr(false);
    void c.call("models.card", { repo }).then(setCard).catch(() => setCardErr(true));
    void act(() => c.call("models.files", { repo }).then(setFiles));
  }, [repo]);   // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {
    useUi.setState(s => ({ modals: s.modals + 1 }));      // the browser webview steps aside while this is up
    return () => useUi.setState(s => ({ modals: Math.max(0, s.modals - 1) }));
  }, []);
  useEffect(() => {
    const key = (e: KeyboardEvent) => { if (e.key === "Escape") onClose(); };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [onClose]);
  const shownFiles = files?.filter(f => !fits || f.mmproj || f.sizeMb + 1024 <= vram);
  const web = `https://huggingface.co/${repo}`;
  const download = (file: string) => void act(() => c.call("models.download", { repo, file }).then(() => useUi.getState().set({ panel: "downloads" })));
  return (
    <>
      <div className="scrim" onClick={onClose} />
      <div className="modal mdl-detail" role="dialog" aria-modal="true" aria-label={repo}>
        <header className="mdl-detail-head">
          <span className="mdl-avatar lg" aria-hidden>{(repo.split("/")[1] ?? repo).slice(0, 1).toUpperCase()}</span>
          <span className="col grow" style={{ gap: 4, minWidth: 0 }}>
            <span className="row wrap" style={{ gap: 8, alignItems: "center" }}>
              <b className="mdl-detail-title">{repo.split("/")[1]}</b>
              <span className="dim mono" style={{ fontSize: 12 }}>{repo.split("/")[0]}</span>
            </span>
            <span className="row wrap" style={{ gap: 6 }}>
              {card?.license && <span className="cx">{card.license}</span>}
              {card?.gated && <span className="tag a">gated: accept its terms on Hugging Face</span>}
              {card && <span className="cx">↓ {count(card.downloads)} · ♥ {count(card.likes)}</span>}
            </span>
          </span>
          <button type="button" className="btn sm ghost" onClick={() => void openUrl(web)}><Icon name="external" size={14} /> Hugging Face</button>
          <button type="button" className="btn sm ghost icon" aria-label="Close" onClick={onClose}><Icon name="x" size={16} /></button>
        </header>
        <div className="mdl-detail-body">
          <section className="mdl-detail-card" aria-label="Model card">
            {card == null && !cardErr && <span className="muted">Reading the model card…</span>}
            {cardErr && <span className="muted">This model has no card on Hugging Face.</span>}
            {card && (card.readme
              ? <Markdown text={card.readme} base={`${web}/blob/main/`} imgBase={`${web}/resolve/main/`} onLink={u => void openUrl(u)} />
              : <span className="muted">This model has no card on Hugging Face.</span>)}
          </section>
          <aside className="mdl-detail-side" aria-label="Downloads for this model">
            {card && (
              <div className="mdl-facts">
                {card.paramsB != null && <span><i>Parameters</i><b>{card.paramsB}B</b></span>}
                {card.arch && <span><i>Architecture</i><b>{card.arch}</b></span>}
                {card.context > 0 && <span><i>Trained context</i><b>{k(card.context)}</b></span>}
                {card.base && <span><i>Based on</i><b title={card.base}>{card.base}</b></span>}
              </div>
            )}
            <span className="label">Builds{vram ? ` · your GPU has ${gb(vram)}` : ""}</span>
            {files == null && <span className="muted">Reading the repository…</span>}
            {shownFiles?.length === 0 && <span className="muted">{fits ? "Nothing here fits your GPU." : "No GGUF files in this repository."}</span>}
            {shownFiles?.map(f => {
              const ft = fit(f.sizeMb + 1024, vram);
              const got = downloads.find(d => d.repo === repo && d.file === f.file && d.state !== "cancelled" && d.state !== "error");
              const have = f.local || got?.state === "done";
              const pct = got ? Math.round((got.doneMb / Math.max(1, got.totalMb)) * 100) : 0;
              const name = f.file.split("/").pop()!;
              return (
                <div key={f.file} className={`mdl-build${f.best ? " best" : ""}`} role="group" aria-label={name}>
                  <span className="row" style={{ gap: 8, minWidth: 0 }}>
                    <b className="mdl-build-quant">{f.quant || (f.mmproj ? "projector" : "GGUF")}</b>
                    <span className="grow" />
                    <span className="mono dim" style={{ fontSize: 12 }}>{gb(f.sizeMb)}{f.parts.length > 1 ? ` · ${f.parts.length} parts` : ""}</span>
                  </span>
                  <span className="mono mdl-build-file" title={f.file}>{name}</span>
                  <span className="row wrap" style={{ gap: 6 }}>
                    {f.best && <span className="tag g" title="The largest build that leaves room for the context on your GPU">★ Best for your GPU</span>}
                    {f.mmproj ? <span className="tag g">vision projector</span> : <span className={`tag ${ft.tone}`}>{ft.text}</span>}
                  </span>
                  {got && got.state !== "done" && (
                    <span className="col" style={{ gap: 4 }}>
                      <div className={`bar${got.state === "paused" ? " paused" : ""}`}><i style={{ width: `${pct}%` }} /></div>
                      <span className="muted" style={{ fontSize: 11.5 }}>{got.state === "paused" ? `Paused at ${pct}%` : got.state === "verifying" ? "Checking the file…" : `${pct}%${got.speedMbS ? ` · ${got.speedMbS} MB/s` : ""}${got.etaS != null ? ` · ${eta(got.etaS)}` : ""}`}</span>
                    </span>
                  )}
                  {have
                    ? <button type="button" className="btn sm" onClick={onLocal}><Icon name="check" size={14} /> Open in My models</button>
                    : got
                      ? <button type="button" className="btn sm ghost" onClick={() => useUi.getState().set({ panel: "downloads" })}><Icon name="download" size={14} /> In downloads</button>
                      : <button type="button" className={`btn sm${f.best ? " pri" : ""}`} aria-label={`Download ${f.file}`} onClick={() => download(f.file)}><Icon name="download" size={14} /> Download</button>}
                </div>
              );
            })}
          </aside>
        </div>
      </div>
    </>
  );
}

type LogChannel = "llama" | "network" | "specialists" | "app";
const LOGS: [LogChannel, string, string][] = [
  ["llama", "llama-server", "Nothing yet. Load a model to see llama-server's output here."],
  ["network", "Network", "No network traffic yet. Every request the backend makes (models, APIs, downloads) and each app connection shows here."],
  ["specialists", "Specialists", "No specialist output yet. The chat, code-search, vision and reasoning servers write here as they start and run."],
  ["app", "Everything else", "Nothing logged yet. The backend's own logs, stdout and stderr show here."],
];

/** The Models page's logs: llama-server (the cortex), the network, the specialist servers, and everything else. */
function ServerLog({ st }: { st: RunStatus }) {
  const [ch, setCh] = usePersisted<LogChannel>("models.logTab", "llama");
  const [follow, setFollow] = useState(true);
  return (
    <div className="col models-col" style={{ height: "100%", gap: 10 }}>
      <div className="row" style={{ gap: 10 }}>
        <nav className="seg sm" aria-label="Which log">
          {LOGS.map(([id, name]) => <button key={id} type="button" className={ch === id ? "on" : ""} aria-pressed={ch === id} onClick={() => setCh(id)}>{name}</button>)}
        </nav>
        <label className="row muted" style={{ marginLeft: "auto", gap: 6, fontSize: 12.5 }}>
          <input type="checkbox" checked={follow} onChange={e => setFollow(e.target.checked)} /> Follow
        </label>
      </div>
      <LogView key={ch} channel={ch} since={ch === "llama" ? st.since : undefined} follow={follow} empty={LOGS.find(x => x[0] === ch)![2]} />
    </div>
  );
}

function LogView({ channel, since, follow, empty }: { channel: LogChannel; since?: unknown; follow: boolean; empty: string }) {
  const c = useBackend();
  const [lines, setLines] = useState<string[]>([]);
  const next = useRef(0);
  const box = useRef<HTMLPreElement>(null);
  useEffect(() => {
    next.current = 0;
    setLines([]);
    let gone = false;
    const pull = () => void c.call("models.logs", channel === "llama" ? { since: next.current } : { since: next.current, channel }).then(r => {
      if (gone) return;
      if (r.next < next.current) { next.current = 0; setLines([]); return; }   // a new run started: the log began again
      next.current = r.next;
      if (r.lines.length) setLines(x => [...x, ...r.lines].slice(-2000));
    }).catch(() => {});
    pull();
    const t = setInterval(pull, LOG_POLL_MS);
    return () => { gone = true; clearInterval(t); };
  }, [c, channel, since]);
  useEffect(() => { const el = box.current; if (el && follow) el.scrollTop = el.scrollHeight; }, [lines, follow]);
  return <pre ref={box} className="mdl-log" aria-label={channel === "llama" ? "Server log" : `${LOGS.find(x => x[0] === channel)![1]} log`}>{lines.length ? lines.join("\n") : empty}</pre>;
}

const pct = (x?: number) => (x == null ? "–" : `${Math.round(x * 100)}%`);

/** What each routed role is for, in plain words, and its icon. */
const ROLE: Record<string, [string, string, IconName]> = {
  summarize: ["Summarize", "Condenses long tool output and files", "book"],
  review: ["Review", "Reads a diff and points out problems", "eye"],
  extract: ["Extract", "Pulls names, paths and facts out of text", "doc"],
  embed_code: ["Search by meaning", "Finds files, notes and code by what they mean, not just their words", "search"],
  reason: ["Reason", "Thinks through a hard step with a larger model", "brain"],
  describe_image: ["Describe images", "Reads screenshots, photos and attached images", "image"],
};
/** The backends a role can go to, named for people. */
const BACKEND: Record<string, string> = {
  specialist: "Chat specialist", internal: "Main model", extractive: "Built-in rules", embedder: "Embedding model",
  graph: "Project map", needle: "Needle (tiny local model)", reasoner: "Reasoner", vision: "Vision specialist",
};
const roleName = (r: string) => ROLE[r]?.[0] ?? r.replace(/_/g, " ").replace(/^./, x => x.toUpperCase());
const backendName = (b: string) => BACKEND[b] ?? b;

const HELPER: Record<string, string> = { chat: "Chat specialist", embed: "Search by meaning", vision: "Vision", reasoner: "Reasoner", "voice-hear": "Speech recognition", "voice-speak": "Voice" };

/** Where the helper models run: the GPU broker puts the ones in demand on the GPU when it has room, the rest on the CPU. */
function GpuPlacement({ tick }: { tick: number }) {
  const c = useBackend();
  const [g, setG] = useState<GpuStatus | null>(null);
  useEffect(() => { void c.call("gpu.status", {}).then(setG).catch(() => setG(null)); }, [c, tick]);
  if (!g || !g.helpers.length) return null;
  const why = g.forceCpu ? "Every helper runs on the CPU (HERZIAN_FORCE_CPU)." : !g.gpu ? "No NVIDIA GPU here, so every helper runs on the CPU." : !g.on ? "The broker is off: helpers stay where they started."
    : `${g.gpu.name ?? "GPU"}: ${Math.max(0, g.budgetMb)} MB the helpers may use. In-demand helpers move up when they fit; the cortex always comes first.`;
  return (
    <section className="route-card gpu-card" aria-label="GPU placement">
      <div className="route-head">
        <span className="route-ic"><Icon name="cpu" size={17} /></span>
        <span className="col" style={{ gap: 2, minWidth: 0, flex: 1 }}><b>GPU placement</b><span className="muted" style={{ fontSize: 12.5 }}>{why}</span></span>
      </div>
      <table className="mdl-table route-table">
        <thead><tr><th align="left">Helper</th><th>Runs on</th><th>VRAM</th><th>Uses/min</th><th>CPU ms</th><th>GPU ms</th></tr></thead>
        <tbody>
          {g.helpers.map(h => (
            <tr key={h.name}><td>{HELPER[h.name] ?? h.name}</td><td align="center"><span className={h.device === "gpu" ? "tag g" : "tag"}>{h.device.toUpperCase()}</span></td>
              <td align="center">{h.needMb} MB</td><td align="center">{h.perMin.toFixed(1)}</td><td align="center">{h.cpuMs}</td><td align="center">{h.gpuMs}</td></tr>
          ))}
        </tbody>
      </table>
      {g.moves.length > 0 && <p className="muted" style={{ fontSize: 12, margin: 0 }}>Last move: {HELPER[g.moves[g.moves.length - 1].helper] ?? g.moves[g.moves.length - 1].helper} to {g.moves[g.moves.length - 1].to.toUpperCase()} ({g.moves[g.moves.length - 1].why})</p>}
    </section>
  );
}

/** The specialist server behind each role. */
const SERVER_OF: Record<string, string> = { describe_image: "vision", reason: "reasoner", embed_code: "embed", summarize: "chat", review: "chat", extract: "chat" };
function whyNot(role: string, sp: Record<string, string>): string {
  const st = sp[SERVER_OF[role] ?? ""] ?? "";
  if (/^downloading/.test(st)) return `Downloading the model · ${st.replace("downloading ", "")}`;
  if (/^download failed/.test(st)) return "Download failed; retries on next launch";
  if (st === "downloaded") return "Starting…";
  if (/^no /.test(st)) return "Model not downloaded";
  return "Not available yet";
}

/** Routing: for each role, which backend serves it now, how the router ranks the rest, and what judging taught it. */
function Routing() {
  const c = useBackend();
  const tick = useTick();
  const [rs, setRs] = useState<RouterStatus | null>(null);
  const [err, setErr] = useState<string | null>(null);
  useEffect(() => { void c.call("router.status", {}).then(setRs).catch(e => setErr(String(e?.message ?? e))); }, [c, tick]);
  // Why a role is not served yet: its specialist server's own status (downloading, not running, no model).
  const [sp, setSp] = useState<Record<string, string>>({});
  useEffect(() => { void c.call("router.interaction", {}).then(r => setSp(r.specialists ?? {})).catch(() => {}); }, [c, tick]);
  const bk = (rs as unknown as { backends?: Record<string, { up?: boolean }> } | null)?.backends ?? {};
  const up = (b: string) => bk[b]?.up !== false;
  const roles = Object.entries(rs ?? {}).filter((e): e is [string, RouterRoleStatus] => Array.isArray((e[1] as RouterRoleStatus).order));
  if (err) return <div className="tag r" role="alert" style={{ margin: "16px 28px 0" }}>{err}</div>;
  if (!rs) return <div className="placeholder">Loading…</div>;
  if (!roles.length) return <div className="placeholder">No roles to route yet.</div>;
  return (
    <div className="col models-col" aria-label="Routing">
      <p className="muted" style={{ margin: "0 0 4px", fontSize: 13 }}>Small jobs go to small models that run beside the cortex. Each role tries its backends in order and uses the first that answers.</p>
      <GpuPlacement tick={tick} />
      <div className="route-grid">
      {roles.map(([role, r]) => {
        const steps = r.order.filter(x => x !== "none");
        const on = r.serving?.name;
        return (
          <section key={role} className={`route-card${on ? "" : " off"}`} aria-label={`Role ${role}`}>
            <div className="route-head">
              <span className="route-ic"><Icon name={ROLE[role]?.[2] ?? "layers"} size={17} /></span>
              <span className="col" style={{ gap: 2, minWidth: 0, flex: 1 }}>
                <b>{roleName(role)}</b>
                {ROLE[role] && <span className="muted ellipsis" style={{ fontSize: 12.5 }}>{ROLE[role][1]}</span>}
              </span>
              <span className={on ? "route-state ok" : "route-state"}>
                <span className={on ? "dot run" : "dot wait"} />{on ? `${backendName(on)}${r.serving?.model && r.serving.model !== on ? ` · ${r.serving.model}` : ""}` : whyNot(role, sp)}
              </span>
            </div>
            <div className="route-steps" aria-label="Tries, in order">
              {steps.map((b, i) => (
                <span key={b} className="row" style={{ gap: 6 }}>
                  {i > 0 && <Icon name="right" size={12} />}
                  <span className={b === on ? "route-step on" : up(b) ? "route-step" : "route-step off"} style={up(b) ? undefined : { opacity: 0.45, textDecoration: "line-through" }}
                    title={[up(b) ? "" : "not available on this computer right now; skipped", r.stats[b] ? `${r.stats[b].calls} calls, ${r.stats[b].fails} failed` : ""].filter(Boolean).join(" · ") || undefined}>{backendName(b)}</span>
                </span>
              ))}
            </div>
            {Object.keys(r.stats).length > 0 && (
              <table className="mdl-table route-table">
                <thead><tr><th align="left">Backend</th><th>Calls</th><th>Failed</th><th>Avg ms</th><th>Quality</th><th>Confidence</th></tr></thead>
                <tbody>
                  {Object.entries(r.stats).map(([name, st]) => (
                    <tr key={name}><td>{backendName(name)}</td><td align="center">{st.calls}</td><td align="center">{st.fails}</td><td align="center">{Math.round(st.ms)}</td>
                      <td align="center">{pct(st.quality)}</td><td align="center">{pct(st.confidence)}</td></tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>
        );
      })}
      </div>
    </div>
  );
}


/** Models > Runtime: the llama.cpp engines on this computer and the optional ones, which runs models (or Auto),
 *  and updates: a button only when a newer build is out. */
function Runtimes({ o, onUpdate }: { o: ModelsOverview; onUpdate: (kind?: EngineKind) => void }) {
  const c = useBackend();
  const e = o.engine;
  const u = e.update;
  const busy = !!u && ["checking", "downloading", "unpacking"].includes(u.state);
  const rows = e.engines ?? [];
  const installed = rows.filter(r => r.installed), optional = rows.filter(r => !r.installed);
  const [checking, setChecking] = useState(false);
  const recheck = () => { setChecking(true); void c.call("models.engineCheck", {}).catch(() => {}).finally(() => setChecking(false)); };
  const ago = e.checked ? Math.round((Date.now() / 1000 - e.checked) / 60) : null;
  const row = (r: EngineRow) => (
    <div key={r.kind} className="li" style={{ alignItems: "center", gap: 10 }}>
      <Icon name={r.kind === "cpu" ? "cpu" : "zap"} size={16} />
      <div className="t" style={{ minWidth: 0, flex: 1 }}>
        <div className="row wrap" style={{ gap: 8 }}>
          <b>{r.label}</b>
          {r.installed && <span className="cx" title={r.path}>{r.build ? `b${r.build}` : r.version || "installed"}</span>}
          {r.running ? <span className="tag g">running the model</span> : r.active ? <span className="tag g">used now</span> : null}
          {r.default && !r.installed && <span className="tag a">needed on this computer</span>}
          {r.failedAt ? <span className="tag r" title="It failed to start a model, so Auto passes it over for a day.">failed recently</span> : null}
        </div>
        <div className="muted" style={{ fontSize: 12 }}>
          {r.installed ? (r.updateAvailable ? `${r.latest} is out` : r.latest ? "up to date" : "installed") : r.latest ? `newest build ${r.latest}` : "not installed"}
          {r.installed && r.path ? <span className="mono dim"> · {r.path}</span> : null}
        </div>
      </div>
      {r.installed
        ? r.updateAvailable && <button type="button" className="btn sm pri" disabled={busy} onClick={() => onUpdate(r.kind)}><Icon name="download" size={13} /> Update to {r.latest}</button>
        : <button type="button" className={`btn sm${r.default ? " pri" : ""}`} disabled={busy} onClick={() => onUpdate(r.kind)}><Icon name="download" size={13} /> Install</button>}
    </div>
  );
  return (
    <div className="col" style={{ gap: 18 }}>
      <div className="row wrap" style={{ gap: 12, justifyContent: "space-between" }}>
        <span className="muted" style={{ fontSize: 12.5 }}>
          llama.cpp runs the models. {e.hardware ? `This computer: ${e.hardware}.` : ""} The NVIDIA and CPU runtimes are installed by default; the others when you ask.
        </span>
        <label className="row" style={{ gap: 6, fontSize: 12.5 }} title="Auto uses the GPU runtime this computer can run, the CPU runtime for CPU-only models, and switches when a runtime fails to start a model.">
          <span className="muted">Runs models with</span>
          <select className="field sm" value={e.pref ?? "auto"} aria-label="Which llama.cpp runtime runs models"
            onChange={ev => void c.call("models.enginePref", { pref: ev.target.value as EngineKind | "auto" })}>
            <option value="auto">Auto (switch by GPU and model)</option>
            {installed.map(r => <option key={r.kind} value={r.kind}>{r.label}</option>)}
          </select>
        </label>
      </div>
      {busy && (
        <div className="tag a" role="status">
          {u!.state === "checking" ? `Finding the newest ${u!.kind ?? ""} build…` : u!.state === "unpacking" ? `Unpacking ${u!.kind ?? ""}…`
            : `Downloading ${u!.file ?? ""} · ${u!.doneMb ?? 0} of ${u!.totalMb ?? "?"} MB`}
        </div>
      )}
      {u?.state === "error" && <span className="tag r" style={{ whiteSpace: "normal" }}>The last install did not finish: {u.error}</span>}
      <div className="col" style={{ gap: 8 }}>
        <span className="label">Installed</span>
        <div className="list">{installed.length ? installed.map(row) : <div className="li muted">No runtime yet.</div>}</div>
      </div>
      {optional.length > 0 && (
        <div className="col" style={{ gap: 8 }}>
          <span className="label">Optional</span>
          <div className="list">{optional.map(row)}</div>
        </div>
      )}
      <span className="row wrap" style={{ gap: 8, fontSize: 12 }}>
        <span className="muted">{ago !== null ? `Checked for updates ${ago < 1 ? "just now" : `${ago} min ago`}.` : "Not checked for updates yet."}</span>
        <button type="button" className="linkish" disabled={checking} onClick={recheck}>{checking ? "checking…" : "check now"}</button>
        {e.checkError && <span className="muted" title={e.checkError}>(could not reach GitHub)</span>}
      </span>
    </div>
  );
}
