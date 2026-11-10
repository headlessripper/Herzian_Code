import type { MemEdge, MemKind, MemNode, MemSource } from "@/contract/types";

export interface MemFilter { sources: Set<MemSource>; kind: MemKind | ""; project: string; search: string; removed: Set<string> }

/** What the graph draws: the memories the filters keep, and the links between them. */
export function filtered(nodes: MemNode[], edges: MemEdge[], f: MemFilter): { nodes: MemNode[]; edges: MemEdge[] } {
  const q = f.search.trim().toLowerCase();
  const kept = nodes.filter(a => !f.removed.has(a.id) && f.sources.has(a.source) && (!f.kind || a.kind === f.kind)
    && (!f.project || a.project === f.project) && (!q || a.label.toLowerCase().includes(q)));
  const ids = new Set(kept.map(n => n.id));
  return { nodes: kept, edges: edges.filter(e => ids.has(e.a) && ids.has(e.b)) };
}
