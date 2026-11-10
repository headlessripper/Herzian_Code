// @vitest-environment node
import { buildMemoryGraph } from "../../mock/memory-graph";
import { filtered } from "./memoryData";
import { gridAt } from "./layout";

describe("memory graph data", () => {
  it("filtering a 5,000-memory graph keeps only links between kept memories, fast", { retry: 2 }, () => {
    const mem = buildMemoryGraph(1, 5000);
    const t0 = performance.now();
    const f = filtered(mem.nodes, mem.edges, { sources: new Set(["lived", "told", "read"]), kind: "", project: "", search: "", removed: new Set() });
    expect(performance.now() - t0).toBeLessThan(500);
    const ids = new Set(f.nodes.map(n => n.id));
    expect(f.nodes.every(n => n.source !== "inferred")).toBe(true);
    expect(f.edges.every(e => ids.has(e.a) && ids.has(e.b))).toBe(true);
    expect(f.nodes.length).toBeGreaterThan(1000);
  });

  it("grid positions run across, then down", () => {
    expect(gridAt(0, 2, 10, 20, 100, 50)).toEqual({ x: 10, y: 20 });
    expect(gridAt(3, 2, 10, 20, 100, 50)).toEqual({ x: 110, y: 70 });
  });
});
