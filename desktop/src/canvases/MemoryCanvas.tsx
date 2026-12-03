import { useSettings } from "@/store/settings";
import { usePersisted } from "@/lib/persist";
import { useCallback, useEffect, useMemo, useState } from "react";
import type { MemGraph, MemKind, MemNode, MemSource, WhyStep } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";
import { CanvasFrame } from "./CanvasFrame";
import { filtered } from "./memoryData";
import { env } from "@/lib/env";
import { MemoryGraph3D, type Highlight, type Layout } from "./MemoryGraph3D";

/** A date for people: "Dec 2, 2026, 10:24 PM". */
const fmtWhen = (iso: string) => { const d = new Date(iso); return iso && !isNaN(d.getTime()) ? d.toLocaleString(undefined, { dateStyle: "medium", timeStyle: "short" }) : iso; };

const TABS = ["Graph", "Timeline", "Procedures"] as const;
type Tab = (typeof TABS)[number];
const SOURCES: MemSource[] = ["lived", "told", "read", "inferred"];
const KINDS: MemKind[] = ["person", "fact", "decision", "procedure", "project", "episode"];
const SOURCE_VAR: Record<MemSource, string> = { lived: "--acc", told: "--told", read: "--read", inferred: "--text-3" };
const SOURCE_MEANS: Record<MemSource, string> = {
  lived: "Alpha did or saw this itself", told: "You (or someone) said so", read: "Read in a file, doc or page", inferred: "Alpha concluded it; never counts as told",
};
/** Debounce for the time scrub (ms). */
const SCRUB_MS = 200;

function WhyList({ steps }: { steps: WhyStep[] | null }) {
  return (
    <div className="list" role="list" aria-label="Why Alpha believes this">
      {steps === null ? <div className="li muted">Asking&hellip;</div> : steps.map((w, i) => (
        <div key={i} className="li" role="listitem">
          <span className={w.source === "lived" ? "dot run" : "dot"} style={w.source === "told" ? { background: "var(--told)" } : w.source === "read" ? { background: "var(--read)" } : undefined} />
          <div className="t"><div>{w.text}</div><div>{w.source} &middot; {w.where}, {w.when}</div></div>
        </div>
      ))}
    </div>
  );
}

/** Memory.dc.html: Alpha's memory as a 3D graph, with filters, a time scrub, and the details and why of each memory. */
export function MemoryCanvas({ sessionId }: { sessionId: string }) {
  const memoryScope = useUi(s => s.memoryScope);
  const c = useBackend();
  const recalled = useSessions(s => s.recalled[sessionId]);
  const [mem, setMem] = useState<MemGraph | null>(null);
  const [dates, setDates] = useState<string[]>([]);
  const [at, setAt] = useState<number>(-1);
  const [tab, setTab] = usePersisted<Tab>("memory.tab", "Graph", t => (TABS as readonly string[]).includes(t));
  const [sources, setSources] = useState<Set<MemSource>>(new Set(SOURCES));
  const [kind, setKind] = useState<MemKind | "">("");
  const [project, setProject] = usePersisted("memory.project", "");
  const [search, setSearch] = usePersisted("memory.search", "");
  const [removed, setRemoved] = useState<Set<string>>(new Set());
  const [patches, setPatches] = useState<Map<string, MemNode>>(new Map());
  const [fit, setFit] = useState(0);
  const [sel, setSel] = useState<string | null>(null);
  const [why, setWhy] = useState<WhyStep[] | null>(null);
  const [highlight, setHighlight] = useState<Highlight>("recalled");
  const [correcting, setCorrecting] = useState(false);
  const [correction, setCorrection] = useState("");
  const [merging, setMerging] = useState(false);
  const [mergeQ, setMergeQ] = useState("");
  const [forgetting, setForgetting] = useState(false);
  const [layout, setLayout] = useState<Layout>("web");
  const [glowOn, setGlow] = useState(true);
  const [orbit, setOrbit] = useState(true);
  const [pulse, setPulse] = useState<string>("");
  const recalledSet = useMemo(() => new Set(recalled ?? []), [recalled]);

  // Memory now, then again whenever Alpha recalls (it may have stored something) and every little while, so what
  // Alpha just learned appears (and flares) while you watch. A time scrub holds the view still.
  const scrubbing = at >= 0;
  useEffect(() => {
    let gone = false, t: ReturnType<typeof setTimeout> | undefined;
    const load = () => void c.call("memory.graph", { scope: memoryScope }).then(g => {
      if (gone) return;
      setMem(g);
      setDates([...new Set(g.nodes.map(n => n.born))].sort());
    }).catch(() => {});
    if (!scrubbing) load();
    const iv = scrubbing ? undefined : setInterval(load, env.MEM_REFRESH_MS);
    const off = c.onEvent(e => {
      if (e.type !== "memory.recalled" || scrubbing) return;
      setPulse(`recalled ${e.nodeIds.length}`);
      clearTimeout(t);
      t = setTimeout(load, 400);
    });
    return () => { gone = true; clearInterval(iv); clearTimeout(t); off(); };
  }, [c, memoryScope, scrubbing]);

  // The time scrub asks the backend for memory as of a date, debounced.
  useEffect(() => {
    if (at < 0 || !dates.length) return;
    const t = setTimeout(() => void c.call("memory.graph", { scope: memoryScope, at: dates[at] }).then(setMem).catch(() => {}), SCRUB_MS);
    return () => clearTimeout(t);
  }, [at, dates, c, memoryScope]);

  const all = useMemo(() => (mem ? mem.nodes.map(n => patches.get(n.id) ?? n).filter(n => !removed.has(n.id)) : []), [mem, patches, removed]);
  const shown = useMemo(() => filtered(all, mem?.edges ?? [], { sources, kind, project, search, removed }),
    [all, mem, sources, kind, project, search, removed]);
  const folded = useUi(s => s.collapsed.inspector);

  const node: MemNode | null = (sel && all.find(n => n.id === sel)) || null;
  const byId = useMemo(() => new Map(all.map(n => [n.id, n])), [all]);
  const connected = useMemo(() => {
    if (!sel || !mem) return [];
    const out: MemNode[] = [];
    for (const e of mem.edges) {
      const other = e.a === sel ? e.b : e.b === sel ? e.a : null;
      const n = other ? byId.get(other) : undefined;
      if (n && !out.includes(n)) out.push(n);
    }
    return out.sort((x, y) => y.strength - x.strength);
  }, [sel, mem, byId]);
  useEffect(() => {
    setWhy(null); setCorrecting(false); setMerging(false);
    if (sel) void c.call("memory.why", { nodeId: sel }).then(setWhy).catch(() => setWhy([]));
  }, [c, sel]);

  const select = useCallback((id: string) => { setSel(id); setSearch(""); }, []);
  const projects = useMemo(() => [...new Set(all.map(n => n.project).filter(Boolean) as string[])].sort(), [all]);
  const hits = search.trim() ? all.filter(n => n.label.toLowerCase().includes(search.trim().toLowerCase())).slice(0, 8) : [];
  const mergeHits = mergeQ.trim() ? all.filter(n => n.id !== sel && n.label.toLowerCase().includes(mergeQ.trim().toLowerCase())).slice(0, 6) : [];

  const correct = async () => {
    if (!node || !correction.trim()) return;
    const n = await c.call("memory.correct", { nodeId: node.id, text: correction.trim() });
    setPatches(p => new Map(p).set(n.id, n));
    setCorrecting(false); setCorrection("");
  };
  const merge = async (other: MemNode) => {
    if (!node) return;
    const n = await c.call("memory.merge", { a: node.id, b: other.id });
    setPatches(p => new Map(p).set(n.id, n));
    setRemoved(r => new Set(r).add(other.id));
    setMerging(false); setMergeQ("");
  };
  const forget = async () => {
    if (!node) return;
    const id = node.id;
    setForgetting(false);
    try {
      await c.call("memory.forget", { nodeId: id });
    } catch (e) {
      useSettings.getState().toast(`Could not forget it: ${e instanceof Error ? e.message : String(e)}`);
      return;
    }
    setRemoved(r => new Set(r).add(id));
    setSel(null);
  };

  const stats = useMemo(() => {
    const kinds = new Map<MemKind, number>();
    let conf = 0;
    for (const n of shown.nodes) { kinds.set(n.kind, (kinds.get(n.kind) ?? 0) + 1); conf += n.strength; }
    return { kinds: KINDS.filter(k => kinds.has(k)).map(k => [k, kinds.get(k)!] as const), links: shown.edges.length,
      conf: shown.nodes.length ? conf / shown.nodes.length : 0, recalled: shown.nodes.filter(n => recalledSet.has(n.id)).length };
  }, [shown, recalledSet]);

  const toggle = (s: MemSource) => setSources(cur => { const n = new Set(cur); if (n.has(s)) n.delete(s); else n.add(s); return n; });

  const inspector = node ? (
    <>
      <div className="col" style={{ gap: 6 }}>
        <span className="label">Selected &middot; {node.kind}</span>
        <h3 className="mem-title">{node.label}</h3>
        <div className="row wrap">
          {recalledSet.has(node.id) && <span className="tag v">recalled now</span>}
          {node.recalledAtStep != null && <span className="tag g">recalled at step {node.recalledAtStep}</span>}
          {node.changedBySleep && <span className="tag g">changed by sleep</span>}
          {node.stale && <span className="tag a">stale</span>}
          {node.contradicted && <span className="tag r">contradicted</span>}
        </div>
      </div>
      <section className="mem-details" aria-label="Details">
        <dl>
          <dt>Kind</dt><dd>{node.kind}</dd>
          <dt>Source</dt><dd><i className="mem-dot" style={{ background: `var(${SOURCE_VAR[node.source]})` }} />{node.source}<span className="dim"> &middot; {SOURCE_MEANS[node.source]}</span></dd>
          <dt>Confidence</dt><dd><span className="mem-bar" aria-hidden><i style={{ width: `${Math.round(node.strength * 100)}%` }} /></span>{node.strength.toFixed(2)}</dd>
          <dt>First stored</dt><dd className="mono">{node.born}</dd>
          <dt>Project</dt><dd>{node.project ?? <span className="dim">none</span>}</dd>
          <dt>Fading</dt><dd>{node.decay ?? (node.stale ? "stale: not used lately" : <span className="dim">holding</span>)}</dd>
          <dt>Links</dt><dd>{connected.length} connected</dd>
          <dt>Id</dt><dd className="mono dim">{node.id}</dd>
        </dl>
      </section>
      {connected.length > 0 && (
        <>
          <div className="label">Connected memories</div>
          <div className="list mem-links" role="list" aria-label="Connected memories">
            {connected.slice(0, 12).map(n => (
              <div key={n.id} role="listitem">
                <button type="button" className="li" onClick={() => setSel(n.id)}>
                  <i className="mem-dot" style={{ background: `var(${SOURCE_VAR[n.source]})` }} />
                  <span className="grow">{n.label}</span><span className="mono dim">{" \u00b7 " + n.kind}</span>
                </button>
              </div>
            ))}
            {connected.length > 12 && <div className="li dim">and {connected.length - 12} more</div>}
          </div>
        </>
      )}
      <div className="label">Why Alpha believes this</div>
      <WhyList steps={why} />
      {node.history && node.history.length > 0 && (
        <>
          <div className="label">Changed over time</div>
          <div className="col" style={{ gap: 8, fontSize: 13 }}>
            {node.history.map((h, i) => <div key={i} className="row"><span className="mono dim" style={{ width: 52, fontSize: 11.5 }}>{h.when}</span>{h.text}</div>)}
          </div>
        </>
      )}
      <div className="row wrap">
        <button className="btn sm" type="button" onClick={() => { setCorrecting(v => !v); setCorrection(node.label); }}><Icon name="pen" size={13} /> Correct it</button>
        <button className="btn sm" type="button" onClick={() => setMerging(v => !v)}>Merge with&hellip;</button>
        <button className="btn sm" type="button" onClick={() => setForgetting(true)}>Forget it</button>
      </div>
      {correcting && (
        <div className="row">
          <input className="field" style={{ flex: 1, minWidth: 0 }} aria-label="Correction" value={correction} onChange={e => setCorrection(e.target.value)} onKeyDown={e => { if (e.key === "Enter") void correct(); }} />
          <button className="btn sm pri" type="button" onClick={() => void correct()}>Save</button>
        </div>
      )}
      {merging && (
        <div className="col" style={{ gap: 6 }}>
          <input className="field" type="search" aria-label="Merge with" placeholder="Find the other memory" value={mergeQ} onChange={e => setMergeQ(e.target.value)} />
          {mergeHits.map(n => <button key={n.id} type="button" className="btn sm ghost" style={{ justifyContent: "flex-start" }} onClick={() => void merge(n)}>{n.label}</button>)}
        </div>
      )}
      <div className="muted" style={{ fontSize: 12, lineHeight: 1.5 }}>Every node keeps where it came from. Inferred ones never count as told, and your correction outranks anything Alpha concluded.</div>
    </>
  ) : <div className="placeholder" style={{ textAlign: "center" }}>Pick a memory on the graph, or search for one.</div>;

  const searchBox = (
    <div className="hsearch" style={{ position: "relative" }}>
      <label className="search" style={{ width: "100%", height: 36 }}>
        <Icon name="search" size={15} />
        <input type="search" aria-label="Search memory" placeholder="Search memory" value={search} onChange={e => setSearch(e.target.value)} />
      </label>
      {hits.length > 0 && (
        <div className="menu" style={{ position: "absolute", top: "calc(100% + 6px)", left: 0, width: 320 }}>
          {hits.map(n => <button key={n.id} type="button" onClick={() => select(n.id)}>{n.label}</button>)}
        </div>
      )}
    </div>
  );

  const list = (rows: MemNode[]) => (
    <div className="col" style={{ padding: 24, gap: 6, overflow: "auto", flex: 1 }}>
      {rows.map(n => (
        <button key={n.id} type="button" className="row" onClick={() => select(n.id)}
          style={{ gap: 12, padding: "6px 10px", borderRadius: 8, border: 0, background: n.id === sel ? "var(--hover)" : "none", color: "var(--text-2)", textAlign: "left", cursor: "pointer", font: "inherit" }}>
          <span className="mono dim" style={{ width: 86, fontSize: 11.5 }}>{n.born}</span>
          <i style={{ width: 9, height: 9, borderRadius: "50%", flex: "none", background: `var(${SOURCE_VAR[n.source]})` }} />
          <span style={{ flex: 1 }}>{n.label}</span><span className="mono dim" style={{ fontSize: 11 }}>{n.kind}</span>
        </button>
      ))}
    </div>
  );

  return (
    <CanvasFrame title="Memory" sessionId={sessionId} tabs={TABS} tab={tab} onTab={setTab} inspector={inspector} selection={sel} extra={searchBox}
      live={<span className="pill" style={{ fontSize: 12.5 }}><Icon name="user" size={14} /> {all.length.toLocaleString()} memories</span>}>
      <div className="row wrap" style={{ flex: "none", gap: 14, padding: "8px 24px", borderBottom: "1px solid var(--line)", fontSize: 12.5, color: "var(--text-3)" }}>
        {SOURCES.map(s => (
          <label key={s} className="row" style={{ gap: 6, cursor: "pointer" }}>
            <input type="checkbox" checked={sources.has(s)} onChange={() => toggle(s)} aria-label={s} />
            <i style={{ width: 9, height: 9, borderRadius: "50%", background: s === "inferred" ? "transparent" : `var(${SOURCE_VAR[s]})`, border: s === "inferred" ? "1.5px dashed var(--text-2)" : undefined }} />{s}
          </label>
        ))}
        <select className="field" style={{ height: 28 }} aria-label="Kind" value={kind} onChange={e => setKind(e.target.value as MemKind | "")}>
          <option value="">every kind</option>{KINDS.map(k => <option key={k} value={k}>{k}</option>)}
        </select>
        <select className="field" style={{ height: 28 }} aria-label="Project" value={project} onChange={e => setProject(e.target.value)}>
          <option value="">every project</option>{projects.map(p => <option key={p} value={p}>{p}</option>)}
        </select>
      </div>
      {tab === "Graph" && (
        <div className="mem3d-wrap">
          <MemoryGraph3D nodes={shown.nodes} edges={shown.edges} sel={sel} recalled={recalledSet} highlight={highlight}
            onSelect={id => setSel(id)} resizeKey={folded} fitSignal={fit} layout={layout} glowOn={glowOn} orbit={orbit} />
          {mem && shown.nodes.length === 0 && (
            <div className="canvas-empty">
              <Icon name="brain" size={22} />
              <b>{mem.nodes?.length ? "Nothing matches these filters" : "No memories yet"}</b>
              <span>{mem.nodes?.length ? "Turn a kind back on or pick every project." : "Alpha remembers what it does, what you tell it and what it reads. Its memories show up here after its first job."}</span>
            </div>
          )}
          <div className="mem3d-tools">
            <nav className="seg sm" aria-label="Layout">
              {([["web", "Web"], ["clusters", "Clusters"], ["time", "Time"]] as [Layout, string][]).map(([l, t]) => (
                <button key={l} type="button" className={layout === l ? "on" : ""} aria-pressed={layout === l} onClick={() => setLayout(l)}>{t}</button>
              ))}
            </nav>
            <button type="button" className={glowOn ? "chip sm on" : "chip sm"} aria-pressed={glowOn} onClick={() => setGlow(v => !v)}><Icon name="sparkles" size={12} /> Glow</button>
            <button type="button" className={orbit ? "chip sm on" : "chip sm"} aria-pressed={orbit} onClick={() => setOrbit(v => !v)}>Drift</button>
          </div>
          <aside className="mem3d-stats" aria-label="Memory at a glance">
            <div className="ms-row"><b>{shown.nodes.length.toLocaleString()}</b> shown<span className="dim"> · {stats.links.toLocaleString()} links</span></div>
            <div className="ms-row">confidence <b>{stats.conf.toFixed(2)}</b>{stats.recalled > 0 && <span className="ms-live"> · {stats.recalled} recalled now</span>}</div>
            {stats.kinds.map(([k, n]) => (
              <button key={k} type="button" className={kind === k ? "ms-kind on" : "ms-kind"} onClick={() => setKind(kind === k ? "" : k)}>
                <span>{k}</span><i style={{ width: `${Math.max(4, (100 * n) / Math.max(1, shown.nodes.length))}%` }} /><span className="mono">{n}</span>
              </button>
            ))}
            {pulse && <div className="ms-row ms-live" role="status">{pulse}</div>}
          </aside>
          <div className="mem3d-hint">
            <span>Drag to orbit &middot; scroll to zoom &middot; click a memory</span>
            <button type="button" className="btn sm ghost" onClick={() => setFit(f => f + 1)}><Icon name="maximize" size={13} /> Fit all</button>
          </div>
        </div>
      )}
      {tab === "Timeline" && list([...all].sort((a, b) => b.born.localeCompare(a.born)).slice(0, 300))}
      {tab === "Procedures" && list(all.filter(n => n.kind === "procedure"))}
      <div className="row" style={{ flex: "none", height: 56, padding: "0 24px", borderTop: "1px solid var(--line)", gap: 16, background: "var(--rail)" }}>
        <span className="label">Time</span>
        <input type="range" aria-label="As of" min={0} max={Math.max(0, dates.length - 1)} value={at < 0 ? dates.length - 1 : at} onChange={e => setAt(Number(e.target.value))} style={{ flex: 1, accentColor: "var(--acc)" }} />
        <span className="mono muted" style={{ fontSize: 12, minWidth: 110 }}>as of {fmtWhen(at < 0 ? mem?.asOf ?? "" : dates[at])}</span>
        <nav className="seg" aria-label="Highlight">
          {([["recalled", "Recalled now"], ["sleep", "Changed by sleep"], ["contradicted", "Contradicted"]] as [Highlight, string][]).map(([h, l]) => (
            <button key={h} type="button" className={highlight === h ? "on" : ""} aria-pressed={highlight === h} onClick={() => setHighlight(h)}>{l}</button>
          ))}
        </nav>
      </div>
      {forgetting && node && (
        <Confirm title="Forget this memory?" confirmLabel="Forget" danger onCancel={() => setForgetting(false)} onConfirm={() => void forget()}
          body={<>&ldquo;{node.label}&rdquo; leaves Alpha&rsquo;s memory. What it learned from it in past jobs stays in their records.</>} />
      )}
    </CanvasFrame>
  );
}
