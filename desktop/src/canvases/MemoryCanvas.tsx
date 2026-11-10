import type Graph from "graphology";
import Sigma from "sigma";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { MemGraph, MemKind, MemNode, MemSource, WhyStep } from "@/contract/types";
import { Icon } from "@/lib/icons";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";
import { CanvasFrame } from "./CanvasFrame";
import { layoutForceAtlas, toGraph } from "./layout";

const TABS = ["Graph", "Timeline", "Procedures"] as const;
type Tab = (typeof TABS)[number];
const SOURCES: MemSource[] = ["lived", "told", "read", "inferred"];
const KINDS: MemKind[] = ["person", "fact", "decision", "procedure", "project", "episode"];
const SOURCE_VAR: Record<MemSource, string> = { lived: "--acc", told: "--told", read: "--read", inferred: "--text-3" };
type Highlight = "recalled" | "sleep" | "contradicted";
type G = Graph<MemNode & { x: number; y: number }>;

const cssVar = (name: string, fallback: string) => {
  if (typeof document === "undefined") return fallback;
  return getComputedStyle(document.documentElement).getPropertyValue(name).trim() || fallback;
};
/** Sigma's highlighted label sits on a white box; this draws it on the theme's panel colour instead. */
function hoverLabel(bg: string, fg: string) {
  return (ctx: CanvasRenderingContext2D, d: { x: number; y: number; size: number; label?: string | null; color: string }, st: { labelSize: number; labelFont: string; labelWeight: string }) => {
    ctx.font = `${st.labelWeight} ${st.labelSize}px ${st.labelFont}`;
    ctx.beginPath(); ctx.arc(d.x, d.y, d.size + 2, 0, Math.PI * 2); ctx.fillStyle = bg; ctx.fill();
    ctx.beginPath(); ctx.arc(d.x, d.y, d.size, 0, Math.PI * 2); ctx.fillStyle = d.color; ctx.fill();
    if (!d.label) return;
    const w = ctx.measureText(d.label).width, h = st.labelSize + 8, x = d.x + d.size + 4, y = d.y - h / 2;
    ctx.fillStyle = bg; ctx.beginPath(); ctx.roundRect(x, y, w + 12, h, 6); ctx.fill();
    ctx.fillStyle = fg; ctx.fillText(d.label, x + 6, d.y + st.labelSize / 3);
  };
}
/** Debounce for the time scrub (ms). */
const SCRUB_MS = 200;

export interface MemFilter { sources: Set<MemSource>; kind: MemKind | ""; project: string; search: string; removed: Set<string> }

/** The graph sigma draws: the laid-out graph minus what the filters leave out. Positions are kept. */
export function filtered(full: G, f: MemFilter): G {
  const g = full.copy() as G;
  const q = f.search.trim().toLowerCase();
  g.forEachNode((n, a) => {
    const keep = !f.removed.has(n) && f.sources.has(a.source) && (!f.kind || a.kind === f.kind)
      && (!f.project || a.project === f.project) && (!q || a.label.toLowerCase().includes(q));
    if (!keep) g.dropNode(n);
  });
  return g;
}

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

/** Memory.dc.html: Alpha's memory as a graph (sigma), with filters, a time scrub, and the why of each node. */
export function MemoryCanvas({ sessionId }: { sessionId: string }) {
  const memoryScope = useUi(s => s.memoryScope);
  const c = useBackend();
  const recalled = useSessions(s => s.recalled[sessionId]);
  const [mem, setMem] = useState<MemGraph | null>(null);
  const [dates, setDates] = useState<string[]>([]);
  const [at, setAt] = useState<number>(-1);
  const [tab, setTab] = useState<Tab>("Graph");
  const [sources, setSources] = useState<Set<MemSource>>(new Set(SOURCES));
  const [kind, setKind] = useState<MemKind | "">("");
  const [project, setProject] = useState("");
  const [search, setSearch] = useState("");
  const [removed, setRemoved] = useState<Set<string>>(new Set());
  const [version, setVersion] = useState(0);
  const [sel, setSel] = useState<string | null>(null);
  const [why, setWhy] = useState<WhyStep[] | null>(null);
  const [highlight, setHighlight] = useState<Highlight>("recalled");
  const [correcting, setCorrecting] = useState(false);
  const [correction, setCorrection] = useState("");
  const [merging, setMerging] = useState(false);
  const [mergeQ, setMergeQ] = useState("");
  const [forgetting, setForgetting] = useState(false);
  const box = useRef<HTMLDivElement>(null);
  const sigma = useRef<Sigma<MemNode & { x: number; y: number }> | null>(null);
  const positions = useRef(new Map<string, { x: number; y: number }>());
  const live = useRef({ sel, recalled: new Set<string>(), highlight, pulse: 0 });
  live.current.sel = sel;
  live.current.recalled = new Set(recalled ?? []);
  live.current.highlight = highlight;

  useEffect(() => {
    void c.call("memory.graph", { scope: memoryScope }).then(g => {
      setMem(g);
      setDates([...new Set(g.nodes.map(n => n.born))].sort());
    }).catch(() => {});
  }, [c, memoryScope]);

  // The time scrub asks the backend for memory as of a date, debounced.
  useEffect(() => {
    if (at < 0 || !dates.length) return;
    const t = setTimeout(() => void c.call("memory.graph", { scope: memoryScope, at: dates[at] }).then(setMem).catch(() => {}), SCRUB_MS);
    return () => clearTimeout(t);
  }, [at, dates, c, memoryScope]);

  const full = useMemo(() => {
    if (!mem) return null;
    const g = toGraph(mem) as G;
    const known = g.filterNodes(n => positions.current.has(n)).length;
    if (known < g.order) {
      layoutForceAtlas(g, g.order > 2000 ? 50 : 200);
      g.forEachNode((n, a) => { if (!positions.current.has(n)) positions.current.set(n, { x: a.x, y: a.y }); });
    }
    g.forEachNode(n => g.mergeNodeAttributes(n, positions.current.get(n)!));
    return g;
  }, [mem]);

  const shown = useMemo(() => (full ? filtered(full, { sources, kind, project, search, removed }) : null),
    // eslint-disable-next-line react-hooks/exhaustive-deps
    [full, sources, kind, project, search, removed, version]);

  // Sigma draws `shown`; the reducers read the live refs so selection and pulses never rebuild it.
  useEffect(() => {
    if (!shown || !box.current || tab !== "Graph") return;
    const col = Object.fromEntries(SOURCES.map(s => [s, cssVar(SOURCE_VAR[s], "#999")])) as Record<MemSource, string>;
    const mind = cssVar("--mind", "#8b5cf6"), edge = cssVar("--line-3", "#333"), label = cssVar("--text-2", "#ccc");
    const s = new Sigma(shown, box.current, {
      allowInvalidContainer: true, renderEdgeLabels: false, labelColor: { color: label }, labelDensity: 0.6, labelRenderedSizeThreshold: 9,
      defaultEdgeColor: edge, zIndex: true, defaultDrawNodeHover: hoverLabel(cssVar("--panel", "#16161a"), cssVar("--text", "#eee")),
      nodeReducer: (n, a) => {
        const d = a as unknown as MemNode;
        const L = live.current;
        const lit = L.highlight === "recalled" ? L.recalled.has(n) : L.highlight === "sleep" ? d.changedBySleep : d.contradicted;
        const base = 3 + d.strength * 9;
        const size = L.recalled.has(n) ? base * (1 + 0.35 * Math.abs(Math.sin(L.pulse))) : base;
        const color = L.recalled.has(n) ? mind : col[d.source];
        return {
          x: a.x as number, y: a.y as number, label: d.label, size,
          color: d.stale ? `${color}66` : color, highlighted: n === L.sel || Boolean(lit), zIndex: n === L.sel || lit ? 2 : 1,
        };
      },
    });
    s.on("clickNode", ({ node }) => setSel(node));
    sigma.current = s;
    return () => { s.kill(); sigma.current = null; };
  }, [shown, tab]);

  useEffect(() => { sigma.current?.refresh({ skipIndexation: true }); }, [sel, highlight]);
  // Folding the inspector widens the board; sigma only watches the window, so it is told.
  const folded = useUi(s => s.collapsed.inspector);
  useEffect(() => { const s = sigma.current as (Sigma & { resize?: () => void }) | null; s?.resize?.(); s?.refresh(); }, [folded]);

  // Recalled nodes pulse while the session holds them.
  useEffect(() => {
    if (!recalled?.length || typeof requestAnimationFrame === "undefined") return;
    let raf = 0;
    const tick = (t: number) => { live.current.pulse = t / 380; sigma.current?.refresh({ skipIndexation: true }); raf = requestAnimationFrame(tick); };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [recalled]);

  const node: MemNode | null = sel && full?.hasNode(sel) && !removed.has(sel) ? (full.getNodeAttributes(sel) as MemNode) : null;
  useEffect(() => {
    setWhy(null); setCorrecting(false); setMerging(false);
    if (sel) void c.call("memory.why", { nodeId: sel }).then(setWhy).catch(() => setWhy([]));
  }, [c, sel]);

  const select = useCallback((id: string) => { setSel(id); setSearch(""); }, []);
  const all = useMemo(() => (full ? full.mapNodes((_, a) => a as MemNode).filter(n => !removed.has(n.id)) : []), [full, removed, version]);
  const projects = useMemo(() => [...new Set(all.map(n => n.project).filter(Boolean) as string[])].sort(), [all]);
  const hits = search.trim() ? all.filter(n => n.label.toLowerCase().includes(search.trim().toLowerCase())).slice(0, 8) : [];
  const mergeHits = mergeQ.trim() ? all.filter(n => n.id !== sel && n.label.toLowerCase().includes(mergeQ.trim().toLowerCase())).slice(0, 6) : [];

  const correct = async () => {
    if (!node || !correction.trim()) return;
    const n = await c.call("memory.correct", { nodeId: node.id, text: correction.trim() });
    full?.mergeNodeAttributes(n.id, n);
    setCorrecting(false); setCorrection(""); setVersion(v => v + 1);
  };
  const merge = async (other: MemNode) => {
    if (!node) return;
    const n = await c.call("memory.merge", { a: node.id, b: other.id });
    full?.mergeNodeAttributes(n.id, n);
    setRemoved(r => new Set(r).add(other.id));
    setMerging(false); setMergeQ("");
  };
  const forget = async () => {
    if (!node) return;
    const id = node.id;
    setForgetting(false);
    await c.call("memory.forget", { nodeId: id });
    setRemoved(r => new Set(r).add(id));
    setSel(null);
  };

  const toggle = (s: MemSource) => setSources(cur => { const n = new Set(cur); if (n.has(s)) n.delete(s); else n.add(s); return n; });

  const inspector = node ? (
    <>
      <div className="col" style={{ gap: 6 }}>
        <span className="label">Selected &middot; {node.source}</span>
        <b style={{ fontSize: 17, fontWeight: 600, lineHeight: 1.3 }}>{node.label}</b>
        <div className="row wrap">
          <span className="tag c">confidence {node.strength.toFixed(2)}</span>
          {node.recalledAtStep != null && <span className="tag g">recalled at step {node.recalledAtStep}</span>}
          {node.decay && <span className="tag g">{node.decay}</span>}
          {node.stale && <span className="tag a">stale</span>}
          {node.contradicted && <span className="tag r">contradicted</span>}
        </div>
      </div>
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
    <div style={{ position: "relative" }}>
      <label className="search" style={{ width: 220, height: 36 }}>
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
      {tab === "Graph" && <div ref={box} className="board" aria-label="Memory graph" style={{ background: "var(--bg)" }} />}
      {tab === "Timeline" && list([...all].sort((a, b) => b.born.localeCompare(a.born)).slice(0, 300))}
      {tab === "Procedures" && list(all.filter(n => n.kind === "procedure"))}
      <div className="row" style={{ flex: "none", height: 56, padding: "0 24px", borderTop: "1px solid var(--line)", gap: 16, background: "var(--rail)" }}>
        <span className="label">Time</span>
        <input type="range" aria-label="As of" min={0} max={Math.max(0, dates.length - 1)} value={at < 0 ? dates.length - 1 : at} onChange={e => setAt(Number(e.target.value))} style={{ flex: 1, accentColor: "var(--acc)" }} />
        <span className="mono muted" style={{ fontSize: 12, minWidth: 110 }}>as of {at < 0 ? mem?.asOf ?? "" : dates[at]}</span>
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
