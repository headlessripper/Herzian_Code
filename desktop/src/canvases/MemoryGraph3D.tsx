import ForceGraph3D, { type ForceGraph3DInstance } from "3d-force-graph";
import { useEffect, useRef } from "react";
import { isLight } from "@/lib/color";
import { AdditiveBlending, CanvasTexture, Group, NormalBlending, Sprite, SpriteMaterial, Vector2, Vector3 } from "three";
import type { MemEdge, MemKind, MemNode, MemSource } from "@/contract/types";
import { env } from "@/lib/env";
import { cull } from "./labels";
import { useAppearance } from "@/store/settings";

/* Alpha's memory as a 3D force graph (WebGL, three.js). Drag to orbit, scroll to zoom, click a memory to fly to it.
 * Node objects are kept across filters and time scrubs, so a memory stays where it was while others come and go.
 * Recalled and selected memories breathe inside a glow, a memory just stored flares where it lands, lit memories
 * bloom, and the graph turns slowly by itself when left alone. Three layouts: Web, Clusters (by kind), Time. */

type N = MemNode & { x?: number; y?: number; z?: number; vx?: number; vy?: number; vz?: number };
type L = { source: string | N; target: string | N };
export type Highlight = "recalled" | "sleep" | "contradicted";
/** Web: memories settle by their links. Clusters: each kind gathers round its own place. Time: oldest far, newest near. */
export type Layout = "web" | "clusters" | "time";

const SOURCE_VAR: Record<MemSource, string> = { lived: "--acc", told: "--told", read: "--read", inferred: "--text-3" };
const KIND_ORDER: MemKind[] = ["person", "fact", "decision", "procedure", "project", "episode"];
const cssVar = (name: string, fallback: string) =>
  (typeof document !== "undefined" && getComputedStyle(document.documentElement).getPropertyValue(name).trim()) || fallback;
/** `#rrggbb` with an alpha; other colour forms pass through (three ignores what it cannot read). */
const fade = (c: string, a: number) => (/^#[0-9a-f]{6}$/i.test(c) ? c + Math.round(a * 255).toString(16).padStart(2, "0") : c);
export { isLight };
const lightNow = () => isLight(cssVar("--bg", "#0b0b0d"));
/** Labels sit this far above their memory (px). */
const LIFT = 7;
const TOUCH_EVENTS = ["pointerdown", "wheel", "keydown"] as const;
const idOf = (e: string | N) => (typeof e === "string" ? e : e.id);
const esc = (s: string) => s.replace(/[&<>"']/g, ch => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[ch]!);

/** The hover card: what the memory says, what kind, where it came from, how sure, how old. */
export function tooltip(n: MemNode): string {
  const flags = [n.stale && "stale", n.contradicted && "contradicted", n.changedBySleep && "changed by sleep"].filter(Boolean).join(" · ");
  return `<div class="mem-tip"><b>${esc(n.label)}</b><span>${esc(n.kind)} · ${esc(n.source)} · confidence ${n.strength.toFixed(2)}</span>`
    + `<span>since ${esc(n.born)}${n.project ? ` · ${esc(n.project)}` : ""}</span>${flags ? `<span class="warn">${esc(flags)}</span>` : ""}</div>`;
}

/** Where the Clusters layout puts each kind: evenly round a ring, alternating above and below. */
export function clusterAnchor(kind: MemKind, radius = env.MEM3D_CLUSTER_RADIUS): { x: number; y: number; z: number } {
  const i = Math.max(0, KIND_ORDER.indexOf(kind)), a = (i / KIND_ORDER.length) * Math.PI * 2;
  return { x: Math.cos(a) * radius, y: (i % 2 ? 1 : -1) * radius * 0.35, z: Math.sin(a) * radius };
}

/** Depth on the Time layout: the oldest memory at the back (-depth/2), the newest at the front (+depth/2). */
export function timeDepth(nodes: MemNode[], depth = env.MEM3D_TIME_DEPTH): Map<string, number> {
  const dates = [...new Set(nodes.map(n => n.born))].sort();
  const at = new Map(dates.map((d, i) => [d, dates.length < 2 ? 0 : (i / (dates.length - 1) - 0.5) * depth]));
  return new Map(nodes.map(n => [n.id, at.get(n.born) ?? 0]));
}

/** A d3 force that pulls each memory toward its target on the axes the target names. */
export function anchorForce(target: (n: N) => { x?: number; y?: number; z?: number }, k: number) {
  let ns: N[] = [];
  const f = (alpha: number) => {
    for (const n of ns) {
      const t = target(n);
      if (t.x != null && n.x != null) n.vx = (n.vx ?? 0) + (t.x - n.x) * k * alpha;
      if (t.y != null && n.y != null) n.vy = (n.vy ?? 0) + (t.y - n.y) * k * alpha;
      if (t.z != null && n.z != null) n.vz = (n.vz ?? 0) + (t.z - n.z) * k * alpha;
    }
  };
  f.initialize = (x: N[]) => { ns = x; };
  return f;
}

/** A soft round glow, drawn once and shared by every halo. Null where there is no 2D canvas. */
let glowTex: CanvasTexture | null | undefined;
function glow(): CanvasTexture | null {
  if (glowTex !== undefined) return glowTex;
  try {
    const c = document.createElement("canvas");
    c.width = c.height = 64;
    const x = c.getContext("2d");
    if (!x) return (glowTex = null);
    const g = x.createRadialGradient(32, 32, 0, 32, 32, 32);
    g.addColorStop(0, "rgba(255,255,255,1)"); g.addColorStop(0.25, "rgba(255,255,255,.55)"); g.addColorStop(1, "rgba(255,255,255,0)");
    x.fillStyle = g; x.fillRect(0, 0, 64, 64);
    return (glowTex = new CanvasTexture(c));
  } catch { return (glowTex = null); }
}
type Halo = { sprite: Sprite; kind: "recalled" | "sel" | "born"; size: number; since: number };

export function MemoryGraph3D({ nodes, edges, sel, recalled, highlight, onSelect, resizeKey, fitSignal, layout = "web", glowOn = true, orbit = true }: {
  nodes: MemNode[]; edges: MemEdge[]; sel: string | null; recalled: Set<string>; highlight: Highlight;
  onSelect: (id: string | null) => void; resizeKey?: unknown;
  /** Bump to fit every memory in view. */
  fitSignal?: number;
  layout?: Layout; glowOn?: boolean; orbit?: boolean;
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
  /** Glows that breathe round recalled and selected memories, and flare once round a memory just stored. */
  const halos = useRef(new Map<string, Halo>());
  const haloGroup = useRef<Group | null>(null);
  const haloLight = useRef(false);
  const born = useRef(new Map<string, number>());
  const loaded = useRef(false);
  const live = useRef({ orbit, sel, last: Date.now() });
  live.current.orbit = orbit; live.current.sel = sel;
  const reframe = useRef<() => void>(() => {});
  const large = nodes.length > env.MEM3D_LARGE;

  // One renderer for the canvas's life.
  useEffect(() => {
    const el = box.current;
    if (!el) return;
    const g = new ForceGraph3D(el, { controlType: "orbit" });
    let framed = false;
    g.showNavInfo(false).enableNodeDrag(false).nodeRelSize(env.MEM3D_NODE_SIZE).nodeOpacity(0.95).linkOpacity(env.MEM3D_LINK_OPACITY)
      .nodeLabel(n => tooltip(n as MemNode))
      .onNodeClick(n => pick.current((n as N).id))
      .onBackgroundClick(() => pick.current(null))
      // Once a layout settles, frame the whole memory.
      .onEngineStop(() => { if (!framed) { framed = true; g.zoomToFit(env.MEM3D_FLY_MS, 40); } });
    reframe.current = () => { framed = false; };
    const fit = () => { if (el.clientWidth && el.clientHeight) g.width(el.clientWidth).height(el.clientHeight); };
    fit();
    const ro = typeof ResizeObserver !== "undefined" ? new ResizeObserver(fit) : null;
    ro?.observe(el);
    fg.current = g;
    // Any touch of the graph stops the idle orbit until the graph is left alone again.
    const touch = () => { live.current.last = Date.now(); };
    for (const ev of TOUCH_EVENTS) el.addEventListener(ev, touch, { passive: true });
    const scene = (g as unknown as { scene?: () => { add?: (o: unknown) => void } | undefined }).scene?.();
    if (scene && typeof scene.add === "function") { const grp = new Group(); scene.add(grp); haloGroup.current = grp; }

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
    // Halos follow their memory, breathe (recalled, selected) or flare and fade (newborn).
    const breathe = (now: number) => {
      for (const [id, h] of halos.current) {
        const n = objs.current.get(id);
        if (n?.x == null || n.y == null || n.z == null) { h.sprite.visible = false; continue; }
        h.sprite.visible = true;
        h.sprite.position.set(n.x, n.y, n.z);
        if (h.kind === "born") {
          const t = (now - h.since) / env.MEM3D_BIRTH_MS;
          if (t >= 1) { haloGroup.current?.remove(h.sprite); h.sprite.material.dispose(); halos.current.delete(id); continue; }
          h.sprite.scale.setScalar(h.size * (1 + 3 * t));
          h.sprite.material.opacity = 0.9 * (1 - t);
        } else {
          const b = 0.5 + 0.5 * Math.sin((now / env.MEM3D_PULSE_MS) * Math.PI * 2);
          h.sprite.scale.setScalar(h.size * (h.kind === "sel" ? 1.15 + 0.15 * b : 0.9 + 0.35 * b));
          h.sprite.material.opacity = h.kind === "sel" ? 0.75 : 0.35 + 0.45 * b;
        }
      }
    };
    // Left alone, the graph turns slowly round what it looks at.
    let prev = 0;
    const turn = (now: number) => {
      const dt = prev ? Math.min(0.1, (now - prev) / 1000) : 0;
      prev = now;
      const S = live.current;
      if (!S.orbit || S.sel || Date.now() - S.last < env.MEM3D_ORBIT_IDLE_S * 1000 || !dt) return;
      const cam = g.camera() as unknown as { position?: Vector3; lookAt?: (v: Vector3) => void } | undefined;
      const ctl = (g.controls() as unknown as { target?: Vector3 } | undefined)?.target;
      if (!cam?.position || !cam.lookAt) return;
      const cx = ctl?.x ?? 0, cz = ctl?.z ?? 0, a = env.MEM3D_ORBIT_SPEED * dt;
      const dx = cam.position.x - cx, dz = cam.position.z - cz;
      cam.position.set(cx + dx * Math.cos(a) - dz * Math.sin(a), cam.position.y, cz + dx * Math.sin(a) + dz * Math.cos(a));
      cam.lookAt(ctl ?? new Vector3(0, 0, 0));
    };
    let raf = 0;
    const tick = (now: number) => {
      if (!document.hidden) { place(); breathe(now); turn(now); }
      raf = requestAnimationFrame(tick);
    };
    if (typeof requestAnimationFrame !== "undefined") raf = requestAnimationFrame(tick);
    return () => {
      cancelAnimationFrame(raf); ro?.disconnect();
      for (const ev of TOUCH_EVENTS) el.removeEventListener(ev, touch);
      for (const h of halos.current.values()) h.sprite.material.dispose();
      halos.current.clear(); haloGroup.current = null;
      g._destructor(); fg.current = null;
    };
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
    const now = performance.now();
    const ns = nodes.map(n => {
      const had = objs.current.get(n.id);
      // A memory that was not there before, after the first load, is new: it flares where it lands.
      if (!had && loaded.current && !born.current.has(n.id)) born.current.set(n.id, now);
      const o = Object.assign(had ?? {}, n) as N;
      keep.set(n.id, o);
      return o;
    });
    if (nodes.length) loaded.current = true;
    objs.current = keep;
    const links: L[] = edges.filter(e => e.a !== e.b && keep.has(e.a) && keep.has(e.b)).map(e => ({ source: e.a, target: e.b }));
    // A large memory draws lighter, so it still turns smoothly on a small GPU: coarse spheres and a short layout.
    g.cooldownTicks(large ? env.MEM3D_COOLDOWN_LARGE : env.MEM3D_COOLDOWN).nodeResolution(large ? env.MEM3D_RESOLUTION_LARGE : env.MEM3D_RESOLUTION);
    g.graphData({ nodes: ns, links });
  }, [nodes, edges, large]);

  // Colours, sizes and lit links follow the selection, the session's recall and the highlight.
  useEffect(() => {
    const g = fg.current;
    if (!g) return;
    const col = Object.fromEntries(Object.entries(SOURCE_VAR).map(([s, v]) => [s, cssVar(v, "#999999")])) as Record<MemSource, string>;
    // Threads take the theme's text colour: white on the dark themes, dark on Paper.
    const mind = cssVar("--mind", "#2dd4bf"), thread = cssVar(lightNow() ? "--text-2" : "--text", "#eeeeee"), acc = cssVar("--acc", "#f0a35e");
    const near = new Set<string>();
    if (sel) for (const e of edges) { if (e.a === sel) near.add(e.b); if (e.b === sel) near.add(e.a); }
    const lit = (n: MemNode) => (highlight === "recalled" ? recalled.has(n.id) : highlight === "sleep" ? Boolean(n.changedBySleep) : Boolean(n.contradicted));
    const touches = (l: L) => sel != null && (idOf(l.source) === sel || idOf(l.target) === sel);
    const light = lightNow();
    const base = light && !large ? env.MEM3D_LINK_WIDTH_LIGHT : 0;
    g.linkOpacity(light ? env.MEM3D_LINK_OPACITY_LIGHT : env.MEM3D_LINK_OPACITY);
    g.backgroundColor(cssVar("--bg", "#0b0b0d"))
      .nodeVal(n => { const m = n as N; return (1 + m.strength * 5) * (m.id === sel ? 1.8 : lit(m) ? 1.4 : 1); })
      .nodeColor(n => {
        const m = n as N;
        const base = recalled.has(m.id) ? mind : m.id === sel ? acc : col[m.source];
        const dim = (sel && m.id !== sel && !near.has(m.id)) || m.stale ? 0.28 : 1;
        return fade(base, dim);
      })
      .linkWidth(l => (touches(l as L) ? Math.max(0.5, base * 1.6) : base))
      // A slight bend lets threads between neighbouring memories read apart.
      .linkCurvature(l => (touches(l as L) ? 0.18 : 0.06))
      // With a memory selected, the threads that do not touch it step back.
      .linkColor(l => (sel && !touches(l as L) ? fade(thread, 0.18) : thread))
      .linkDirectionalParticleColor(() => acc)
      // Moving particles cost a draw each frame; a large memory goes without them.
      .linkDirectionalParticles(l => (!large && (touches(l as L) || (recalled.has(idOf((l as L).source)) && recalled.has(idOf((l as L).target)))) ? 3 : 0))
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
  }, [sel, recalled, highlight, edges, nodes, theme, large]);

  // The layout: an extra force pulls each memory toward its kind's place, or its date's depth.
  useEffect(() => {
    const g = fg.current;
    if (!g) return;
    const depth = layout === "time" ? timeDepth(nodes) : null;
    const f = layout === "clusters" ? anchorForce(n => clusterAnchor(n.kind), env.MEM3D_ANCHOR_PULL)
      : depth ? anchorForce(n => ({ z: depth.get(n.id) ?? 0 }), env.MEM3D_ANCHOR_PULL) : null;
    g.d3Force("anchor", f as never);
    reframe.current();
    g.d3ReheatSimulation();
  }, [layout, nodes]);

  // Bloom: lit memories glow. Off for a large memory, where it would cost too much per frame.
  useEffect(() => {
    const g = fg.current, el = box.current;
    if (!g || !el || !glowOn || large || lightNow()) return;
    const comp = (g as unknown as { postProcessingComposer?: () => { addPass?: (p: unknown) => void; removePass?: (p: unknown) => void } | undefined })
      .postProcessingComposer?.();
    if (!comp || typeof comp.addPass !== "function") return;
    let pass: { enabled: boolean } | null = null, gone = false;
    void import("three/examples/jsm/postprocessing/UnrealBloomPass.js").then(({ UnrealBloomPass }) => {
      if (gone) return;
      pass = new UnrealBloomPass(new Vector2(el.clientWidth || 512, el.clientHeight || 512), env.MEM3D_BLOOM, env.MEM3D_BLOOM_RADIUS, env.MEM3D_BLOOM_THRESHOLD);
      comp.addPass!(pass);
    }).catch(() => {});
    return () => { gone = true; if (pass) comp.removePass?.(pass); };
  }, [glowOn, large, theme]);

  // Which memories carry a halo now: the selected one, what this session recalled, and what was just stored.
  useEffect(() => {
    const grp = haloGroup.current, tex = grp ? glow() : null;
    if (!grp || !tex) return;
    const mind = cssVar("--mind", "#2dd4bf"), acc = cssVar("--acc", "#f0a35e"), fresh = cssVar("--acc-3", "#f59e0b");
    const light = lightNow();
    if (light !== haloLight.current) {               // the theme changed: rebuild every halo with the right blending
      for (const h of halos.current.values()) { grp.remove(h.sprite); h.sprite.material.dispose(); }
      halos.current.clear();
      haloLight.current = light;
    }
    const want = new Map<string, Halo["kind"]>();
    for (const id of recalled) want.set(id, "recalled");
    if (sel) want.set(sel, "sel");
    const now = performance.now();
    for (const [id, t] of born.current) {
      if (now - t < env.MEM3D_BIRTH_MS) { if (!want.has(id)) want.set(id, "born"); } else born.current.delete(id);
    }
    for (const [id, h] of halos.current) {
      if (want.get(id) !== h.kind) { grp.remove(h.sprite); h.sprite.material.dispose(); halos.current.delete(id); }
    }
    const byId = new Map(nodes.map(n => [n.id, n]));
    for (const [id, kind] of want) {
      const m = byId.get(id);
      if (halos.current.has(id) || !m) continue;
      const sprite = new Sprite(new SpriteMaterial({ map: tex, color: kind === "sel" ? acc : kind === "born" ? fresh : mind,
        transparent: true, opacity: light ? 0.32 : 0.6, depthWrite: false, blending: light ? NormalBlending : AdditiveBlending }));
      const size = env.MEM3D_NODE_SIZE * (4 + m.strength * 6);
      sprite.scale.setScalar(size);
      grp.add(sprite);
      halos.current.set(id, { sprite, kind, size, since: born.current.get(id) ?? now });
    }
  }, [sel, recalled, nodes, theme]);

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
      <div ref={box} className="board mem3d" role="img" aria-label="Memory graph in 3D" data-layout={layout} />
      <div ref={layer} className="mem3d-labels" aria-hidden />
    </>
  );
}
