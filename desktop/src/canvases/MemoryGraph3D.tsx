import ForceGraph3D, { type ForceGraph3DInstance } from "3d-force-graph";
import { useEffect, useRef } from "react";
import { Vector3 } from "three";
import type { MemEdge, MemNode, MemSource } from "@/contract/types";
import { env } from "@/lib/env";
import { cull } from "./labels";
import { useAppearance } from "@/store/settings";

/* Alpha's memory as a 3D force graph (WebGL, three.js). Drag to orbit, scroll to zoom, click a memory to fly to it.
 * Node objects are kept across filters and time scrubs, so a memory stays where it was while others come and go. */

type N = MemNode & { x?: number; y?: number; z?: number };
type L = { source: string | N; target: string | N };
export type Highlight = "recalled" | "sleep" | "contradicted";

const SOURCE_VAR: Record<MemSource, string> = { lived: "--acc", told: "--told", read: "--read", inferred: "--text-3" };
const cssVar = (name: string, fallback: string) =>
  (typeof document !== "undefined" && getComputedStyle(document.documentElement).getPropertyValue(name).trim()) || fallback;
/** `#rrggbb` with an alpha; other colour forms pass through (three ignores what it cannot read). */
const fade = (c: string, a: number) => (/^#[0-9a-f]{6}$/i.test(c) ? c + Math.round(a * 255).toString(16).padStart(2, "0") : c);
/** Labels sit this far above their memory (px). */
const LIFT = 7;
const idOf = (e: string | N) => (typeof e === "string" ? e : e.id);
const esc = (s: string) => s.replace(/[&<>"']/g, ch => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]!);

/** The hover card: what the memory says, what kind, where it came from, how sure, how old. */
export function tooltip(n: MemNode): string {
  const flags = [n.stale && "stale", n.contradicted && "contradicted", n.changedBySleep && "changed by sleep"].filter(Boolean).join(" · ");
  return `<div class="mem-tip"><b>${esc(n.label)}</b><span>${esc(n.kind)} · ${esc(n.source)} · confidence ${n.strength.toFixed(2)}</span>`
    + `<span>since ${esc(n.born)}${n.project ? ` · ${esc(n.project)}` : ""}</span>${flags ? `<span class="warn">${esc(flags)}</span>` : ""}</div>`;
}

export function MemoryGraph3D({ nodes, edges, sel, recalled, highlight, onSelect, resizeKey, fitSignal }: {
  nodes: MemNode[]; edges: MemEdge[]; sel: string | null; recalled: Set<string>; highlight: Highlight;
  onSelect: (id: string | null) => void; resizeKey?: unknown;
  /** Bump to fit every memory in view. */
  fitSignal?: number;
}) {
  const box = useRef<HTMLDivElement>(null);
  const fg = useRef<ForceGraph3DInstance | null>(null);
  const objs = useRef(new Map<string, N>());
  const pick = useRef(onSelect);
  pick.current = onSelect;
  const flown = useRef<string | null>(null);
  const theme = useAppearance(s => s.a.theme);
  /** The label layer: one element per named memory, placed over the canvas each frame. */
  const layer = useRef<HTMLDivElement>(null);
  const tags = useRef(new Map<string, { el: HTMLDivElement; w: number; h: number }>());

  // One renderer for the canvas's life.
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const g = new ForceGraph3D(el, { controlType: "orbit" });
    g.showNavInfo(false).enableNodeDrag(false).nodeRelSize(env.MEM3D_NODE_SIZE).nodeOpacity(0.95).linkOpacity(env.MEM3D_LINK_OPACITY)
      .nodeLabel(n => tooltip(n as MemNode))
      .onNodeClick(n => pick.current((n as N).id))
      .onBackgroundClick(() => pick.current(null))
      // Once the first layout settles, frame the whole memory.
      .onEngineStop(() => { if (!framed) { framed = true; g.zoomToFit(env.MEM3D_FLY_MS, 40); } });
    let framed = false;
    const fit = () => { if (el.clientWidth && el.clientHeight) g.width(el.clientWidth).height(el.clientHeight); };
    fit();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(fit) : null;
    ro?.observe(el);
    fg.current = g;
    // Labels follow their memories on screen; where two collide, the more important one shows (map-style).
    const v = new Vector3();
    const place = () => {
      const w = el.clientWidth, h = el.clientHeight;
      if (!w || !h || tags.current.size === 0) return;
      const cam = g.camera();
      const items: { id: string; p: number; r: { left: number; top: number; right: number; bottom: number }; el: HTMLDivElement }[] = [];
      for (const [id, t] of tags.current) {
        const n = objs.current.get(id);
        if (n?.x == null || n.y == null || n.z == null) { t.el.classList.add("hid"); continue; }
        v.set(n.x, n.y, n.z).project(cam);
        if (v.z > 1 || Math.abs(v.x) > 1 || Math.abs(v.y) > 1) { t.el.classList.add("hid"); continue; }
        const x = ((v.x + 1) / 2) * w, y = ((1 - v.y) / 2) * h - LIFT;
        t.el.style.transform = `translate(${Math.round(x - t.w / 2)}px, ${Math.round(y - t.h)}px)`;
        items.push({ id, p: Number(t.el.dataset.p), r: { left: x - t.w / 2, top: y - t.h, right: x + t.w / 2, bottom: y }, el: t.el });
      }
      const show = cull(items);
      for (const it of items) it.el.classList.toggle("hid", !show.has(it.id));
    };
    let raf = 0;
    const tick = () => { if (!document.hidden) place(); raf = requestAnimationFrame(tick); };
    if (typeof requestAnimationFrame !== "undefined") raf = requestAnimationFrame(tick);
    return () => { cancelAnimationFrame(raf); ro?.disconnect(); g._destructor(); fg.current = null; };
  }, []);

  useEffect(() => {
    const el = box.current, g = fg.current;
    if (el && g && el.clientWidth) g.width(el.clientWidth).height(el.clientHeight);
  }, [resizeKey]);

  // The data: reuse each memory's object so its position survives.
  useEffect(() => {
    const g = fg.current;
    if (!g) return;
    const keep = new Map<string, N>();
    const ns = nodes.map(n => {
      const o = Object.assign(objs.current.get(n.id) ?? {}, n) as N;
      keep.set(n.id, o);
      return o;
    });
    objs.current = keep;
    const links: L[] = edges.filter(e => e.a !== e.b && keep.has(e.a) && keep.has(e.b)).map(e => ({ source: e.a, target: e.b }));
    // A large memory draws lighter, so it still turns smoothly on a small GPU: coarse spheres and a short layout.
    const large = ns.length > env.MEM3D_LARGE;
    g.cooldownTicks(large ? env.MEM3D_COOLDOWN_LARGE : env.MEM3D_COOLDOWN).nodeResolution(large ? env.MEM3D_RESOLUTION_LARGE : env.MEM3D_RESOLUTION);
    g.graphData({ nodes: ns, links });
  }, [nodes, edges]);

  // Colours, sizes and lit links follow the selection, the session's recall and the highlight.
  useEffect(() => {
    const g = fg.current;
    if (!g) return;
    const col = Object.fromEntries(Object.entries(SOURCE_VAR).map(([s, v]) => [s, cssVar(v, "#999999")])) as Record<MemSource, string>;
    // Threads take the theme's text colour: white on the dark themes, dark on Paper.
    const mind = cssVar("--mind", "#2dd4bf"), thread = cssVar("--text", "#eeeeee"), acc = cssVar("--acc", "#f0a35e");
    const near = new Set<string>();
    if (sel) for (const e of edges) { if (e.a === sel) near.add(e.b); if (e.b === sel) near.add(e.a); }
    const lit = (n: MemNode) => (highlight === "recalled" ? recalled.has(n.id) : highlight === "sleep" ? Boolean(n.changedBySleep) : Boolean(n.contradicted));
    const touches = (l: L) => sel != null && (idOf(l.source) === sel || idOf(l.target) === sel);
    g.backgroundColor(cssVar("--bg", "#0b0b0d"))
      .nodeVal(n => { const m = n as N; return (1 + m.strength * 5) * (m.id === sel ? 1.8 : lit(m) ? 1.4 : 1); })
      .nodeColor(n => {
        const m = n as N;
        const base = recalled.has(m.id) ? mind : m.id === sel ? acc : col[m.source];
        const dim = (sel && m.id !== sel && !near.has(m.id)) || m.stale ? 0.28 : 1;
        return fade(base, dim);
      })
      .linkWidth(l => (touches(l as L) ? 0.5 : 0))
      // With a memory selected, the threads that do not touch it step back.
      .linkColor(l => (sel && !touches(l as L) ? fade(thread, 0.18) : thread))
      .linkDirectionalParticleColor(() => acc)
      // Moving particles cost a draw each frame; a large memory goes without them.
      .linkDirectionalParticles(l => (nodes.length <= env.MEM3D_LARGE && (touches(l as L) || (recalled.has(idOf((l as L).source)) && recalled.has(idOf((l as L).target)))) ? 3 : 0))
      .linkDirectionalParticleWidth(1.8);

    // Labels from the start: the strongest memories, plus the selected one, its neighbours and what is recalled now.
    const named = new Set([...nodes].sort((a, b) => b.strength - a.strength).slice(0, env.MEM3D_LABELS).map(n => n.id));
    if (sel) { named.add(sel); for (const id of near) named.add(id); }
    for (const id of recalled) named.add(id);
    const byId = new Map(nodes.map(n => [n.id, n]));
    const cut = env.MEM3D_LABEL_CHARS, box = layer.current;
    for (const [id, t] of tags.current) if (!named.has(id) || !byId.has(id)) { t.el.remove(); tags.current.delete(id); }
    if (!box) return;
    for (const id of named) {
      const m = byId.get(id);
      if (!m) continue;
      let t = tags.current.get(id);
      if (!t) {
        const el = document.createElement("div");
        el.dataset.id = id;
        el.className = "mem-label hid";
        box.appendChild(el);
        t = { el, w: 0, h: 0 };
        tags.current.set(id, t);
      }
      const cls = m.id === sel ? "mem-label on" : near.has(m.id) ? "mem-label near" : "mem-label";
      const text = m.label.length > cut ? m.label.slice(0, cut - 1) + "…" : m.label;
      // Who wins a collision: the selected memory, then its neighbours, then what is recalled, then the strongest.
      t.el.dataset.p = String((m.id === sel ? 3 : near.has(m.id) ? 2 : recalled.has(m.id) ? 1 : 0) + m.strength);
      if (t.el.textContent !== text || !t.el.className.startsWith(cls)) {
        t.el.textContent = text;
        t.el.className = cls + (t.el.classList.contains("hid") ? " hid" : "");
        t.w = t.el.offsetWidth; t.h = t.el.offsetHeight;
      }
    }
  }, [sel, recalled, highlight, edges, nodes, theme]);

  // Fly to a newly selected memory.
  useEffect(() => {
    const g = fg.current;
    if (!g || !sel || flown.current === sel) return;
    const n = objs.current.get(sel);
    if (!n || n.x == null || n.y == null || n.z == null) return;
    flown.current = sel;
    const d = env.MEM3D_FOCUS_DISTANCE, r = Math.hypot(n.x, n.y, n.z) || 1, k = 1 + d / r;
    g.cameraPosition({ x: n.x * k, y: n.y * k, z: n.z * k }, { x: n.x, y: n.y, z: n.z }, env.MEM3D_FLY_MS);
  });
  useEffect(() => { if (!sel) flown.current = null; }, [sel]);

  useEffect(() => { if (fitSignal) fg.current?.zoomToFit(env.MEM3D_FLY_MS, 40); }, [fitSignal]);

  return (
    <>
      <div ref={box} className="board mem3d" role="img" aria-label="Memory graph in 3D" />
      <div ref={layer} className="mem3d-labels" aria-hidden />
    </>
  );
}

