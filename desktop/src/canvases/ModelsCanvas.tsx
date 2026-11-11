import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { HfFile, HfRepo, LocalModel, ModelDownload, ModelsOverview, RunEstimate, RunSettings, RunStatus } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { pickFolder } from "@/native/tauri";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { CanvasFrame } from "./CanvasFrame";

const TABS = ["My models", "Discover", "Server log"] as const;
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
  const [tab, setTab] = useState<Tab>("My models");
  const [sel, setSel] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);
  const [del, setDel] = useState<LocalModel | null>(null);
  const load = useCallback(() => void c.call("models.list", {}).then(setO).catch(e => setErr(String(e?.message ?? e))), [c]);
  useEffect(load, [load]);
  useEffect(() => c.onEvent(e => {
    if (e.type === "models.status") setO(x => (x ? { ...x, status: e.status } : x));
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
            <Engine o={o} vram={vram} onStop={() => void stop()} onAutostart={on => void act(() => c.call("models.autostart", { on }).then(load))} />
            {models.length === 0 && (
              <div className="mdl-empty">
                <Icon name="box" size={22} />
                <b>No models on this computer yet</b>
                <span className="muted">Download one from Hugging Face, or point Alpha Code at a folder of GGUF files (LM Studio's folder is found on its own).</span>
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
                        {m.vision && <span className="tag g">vision</span>}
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

function Engine({ o, vram, onStop, onAutostart }: { o: ModelsOverview; vram: number; onStop: () => void; onAutostart: (on: boolean) => void }) {
  const g = o.gpus[0];
  const st = o.status;
  return (
    <div className="mdl-engine">
      <div className="col" style={{ gap: 4, minWidth: 0 }}>
        <span className="label">Runtime</span>
        {o.engine.found
          ? <span className="row" style={{ gap: 8 }}><b>llama.cpp</b><span className="cx">{o.engine.version || "llama-server"}</span><span className="tag g">{o.engine.backend.toUpperCase()}</span></span>
          : <span className="tag r">llama-server is missing from this install</span>}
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
          <span>Load the last model when Alpha Code opens</span>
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
  const dirty = JSON.stringify(s) !== JSON.stringify(m.settings);
  const save = async () => {
    try { await c.call("models.settings", { path: m.path, patch: s }); setSaved("Saved"); onSaved(); } catch (e) { setSaved(e instanceof Error ? e.message : String(e)); }
  };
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
          <Pick label="Thinking" value={s.reasoning} options={[["deepseek", "Separate the thinking"], ["auto", "Model default"], ["none", "Leave it in the reply"]] as const} onChange={v => set("reasoning", v)} />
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
        <button type="button" className="btn sm" disabled={!dirty} onClick={() => void save()}>Save</button>
        <button type="button" className="btn sm ghost" onClick={() => void reset()}>Reset</button>
        {onDelete && <button type="button" className="btn sm ghost" style={{ marginLeft: "auto", color: "var(--bad)" }} onClick={onDelete}><Icon name="trash" size={14} /> Delete</button>}
      </div>
      {saved && <span className="muted" role="status" style={{ fontSize: 12 }}>{saved}</span>}
      {st.state === "error" && st.model === m.path && <span className="tag r" role="alert" style={{ whiteSpace: "normal" }}>{st.error}</span>}
    </>
  );
}

function Discover({ vram, downloads, act, onLocal }: { vram: number; downloads: ModelDownload[]; act: (f: () => Promise<unknown>) => Promise<void>; onLocal: () => void }) {
  const c = useBackend();
  const [q, setQ] = useState("");
  const [repos, setRepos] = useState<HfRepo[] | null>(null);
  const [repo, setRepo] = useState<string | null>(null);
  const [files, setFiles] = useState<HfFile[] | null>(null);
  const [busy, setBusy] = useState(false);
  const search = (query: string) => { setBusy(true); void act(() => c.call("models.search", { query }).then(setRepos)).finally(() => setBusy(false)); };
  const open = (r: string) => { setRepo(r); setFiles(null); void act(() => c.call("models.files", { repo: r }).then(setFiles)); };
  const live = downloads.filter(d => d.state === "running" || d.state === "error");
  const done = downloads.filter(d => d.state === "done");
  return (
    <div className="col models-col">
      <form className="row" style={{ gap: 8 }} onSubmit={e => { e.preventDefault(); search(q.trim()); }}>
        <span className="field row grow" style={{ gap: 8, alignItems: "center" }}>
          <Icon name="search" size={15} />
          <input aria-label="Search Hugging Face" placeholder="Search Hugging Face for GGUF models: qwen, llama, gemma, coder…" value={q} onChange={e => setQ(e.target.value)}
            style={{ border: 0, outline: 0, background: "transparent", color: "inherit", font: "inherit", flex: 1 }} />
        </span>
        <button type="submit" className="btn sm pri" disabled={busy}>{busy ? "Searching…" : "Search"}</button>
      </form>
      {(live.length > 0 || done.length > 0) && (
        <div className="col" style={{ gap: 8 }}>
          <span className="label">Downloads</span>
          {[...live, ...done].map(d => (
            <div key={d.id} className="mdl-dl">
              <Icon name={d.state === "done" ? "check" : "download"} size={15} />
              <span className="col grow" style={{ gap: 4, minWidth: 0 }}>
                <span className="row" style={{ gap: 8 }}><b style={{ fontSize: 13 }}>{d.file}</b><span className="dim mono" style={{ fontSize: 11.5 }}>{d.repo}</span></span>
                {d.state === "running" && <div className="bar"><i style={{ width: `${Math.round((d.doneMb / Math.max(1, d.totalMb)) * 100)}%` }} /></div>}
                <span className="muted" style={{ fontSize: 12 }}>{d.state === "error" ? d.error : d.state === "done" ? "Downloaded" : `${gb(d.doneMb)} of ${gb(d.totalMb)}`}</span>
              </span>
              {d.state === "running" && <button type="button" className="btn sm ghost" aria-label={`Cancel ${d.file}`} onClick={() => void act(() => c.call("models.cancel", { id: d.id }))}>Cancel</button>}
              {d.state === "done" && <button type="button" className="btn sm" onClick={onLocal}>Open in My models</button>}
            </div>
          ))}
        </div>
      )}
      <div className="mdl-discover">
        <div className="col" style={{ gap: 6, minWidth: 0 }}>
          {repos == null && <div className="muted" style={{ fontSize: 13 }}>Search for a model family to see the GGUF builds people publish. Bigger files are smarter and slower; Q4_K_M is a good default.</div>}
          {repos?.length === 0 && <div className="muted">No GGUF models match.</div>}
          {repos?.map(r => (
            <button key={r.repo} type="button" className={`mdl-repo${repo === r.repo ? " on" : ""}`} onClick={() => open(r.repo)}>
              <b>{r.repo.split("/")[1]}</b>
              <span className="dim mono" style={{ fontSize: 11.5 }}>{r.repo.split("/")[0]}</span>
              <span className="muted" style={{ fontSize: 11.5 }}>{r.downloads.toLocaleString()} downloads · {r.likes} likes</span>
            </button>
          ))}
        </div>
        {repo && (
          <div className="col" style={{ gap: 6, minWidth: 0 }}>
            <span className="label">{repo}</span>
            {files == null && <span className="muted">Reading the repository…</span>}
            {files?.length === 0 && <span className="muted">No GGUF files in this repository.</span>}
            {files?.map(f => {
              const ft = fit(f.sizeMb + 1024, vram);
              const got = downloads.find(d => d.repo === repo && d.file === f.file && d.state !== "cancelled" && d.state !== "error");
              return (
                <div key={f.file} className="mdl-file-row">
                  <span className="col grow" style={{ gap: 3, minWidth: 0 }}>
                    <span className="mono" style={{ fontSize: 12.5, overflow: "hidden", textOverflow: "ellipsis" }} title={f.file}>{f.file.split("/").pop()}</span>
                    <span className="row wrap" style={{ gap: 6 }}>
                      {f.quant && <span className="cx">{f.quant}</span>}
                      <span className="cx">{gb(f.sizeMb)}{f.parts.length > 1 ? ` in ${f.parts.length} parts` : ""}</span>
                      {f.mmproj ? <span className="tag g">vision projector</span> : <span className={`tag ${ft.tone}`}>{ft.text}</span>}
                    </span>
                  </span>
                  <button type="button" className="btn sm" aria-label={`Download ${f.file}`} disabled={!!got}
                    onClick={() => void act(() => c.call("models.download", { repo, file: f.file }))}><Icon name="download" size={14} /> {got ? (got.state === "done" ? "Downloaded" : "Downloading") : "Download"}</button>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
}

function ServerLog({ st }: { st: RunStatus }) {
  const c = useBackend();
  const [lines, setLines] = useState<string[]>([]);
  const next = useRef(0);
  const box = useRef<HTMLPreElement>(null);
  useEffect(() => {
    next.current = 0;
    setLines([]);
    let gone = false;
    const pull = () => void c.call("models.logs", { since: next.current }).then(r => {
      if (gone) return;
      if (r.next < next.current) { next.current = 0; setLines([]); return; }   // a new run started: the log began again
      next.current = r.next;
      if (r.lines.length) setLines(x => [...x, ...r.lines].slice(-2000));
    }).catch(() => {});
    pull();
    const t = setInterval(pull, LOG_POLL_MS);
    return () => { gone = true; clearInterval(t); };
  }, [c, st.since]);
  useEffect(() => { const el = box.current; if (el) el.scrollTop = el.scrollHeight; }, [lines]);
  return (
    <div className="col models-col" style={{ height: "100%" }}>
      <pre ref={box} className="mdl-log" aria-label="Server log">{lines.length ? lines.join("\n") : "Nothing yet. Load a model to see llama-server's output here."}</pre>
    </div>
  );
}
