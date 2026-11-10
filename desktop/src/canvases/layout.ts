import Graph from "graphology";
import forceAtlas2 from "graphology-layout-forceatlas2";
import type { MemGraph, MemNode } from "@/contract/types";

/** A stable number in [0, 1) from a string (FNV-1a). */
function hash01(s: string, salt: number) {
  let h = 2166136261 ^ salt;
  for (let i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); }
  return ((h >>> 0) % 100000) / 100000;
}

/** The memory graph as graphology: node attributes are the MemNode's fields. */
export function toGraph(mem: MemGraph): Graph<MemNode & { x: number; y: number }> {
  const g = new Graph<MemNode & { x: number; y: number }>({ type: "undirected", multi: false });
  for (const n of mem.nodes) g.mergeNode(n.id, { ...n, x: 0, y: 0 });
  for (const e of mem.edges) if (e.a !== e.b && g.hasNode(e.a) && g.hasNode(e.b)) g.mergeEdge(e.a, e.b);
  return g;
}

/** ForceAtlas2, seeded from id hashes so a graph lays out the same way on every open. */
export function layoutForceAtlas(g: Graph, iterations = 200): void {
  const spread = Math.sqrt(g.order) * 10;
  g.forEachNode(n => g.mergeNodeAttributes(n, { x: (hash01(n, 1) - 0.5) * spread, y: (hash01(n, 2) - 0.5) * spread }));
  if (g.order < 2) return;
  const settings = forceAtlas2.inferSettings(g);
  // Barnes-Hut past 500 nodes; a coarser theta past 2,000 keeps a 5,000-node memory under a second.
  forceAtlas2.assign(g, { iterations, settings: { ...settings, barnesHutOptimize: g.order > 500, barnesHutTheta: g.order > 2000 ? 1 : 0.5 } });
}

/** Grid positions for cards past the ones the board places (canvases with more nodes than the board drew). */
export function gridAt(i: number, cols: number, x0: number, y0: number, dx: number, dy: number) {
  return { x: x0 + (i % cols) * dx, y: y0 + Math.floor(i / cols) * dy };
}
