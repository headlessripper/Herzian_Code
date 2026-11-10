// @vitest-environment node
import { buildMemoryGraph } from "../../mock/memory-graph";
import { layoutForceAtlas, toGraph } from "./layout";

describe("memory layout", () => {
  it("layout is deterministic", () => {
    const mem = buildMemoryGraph(3, 300);
    const a = toGraph(mem), b = toGraph(mem);
    layoutForceAtlas(a, 60);
    layoutForceAtlas(b, 60);
    const pos = (g: typeof a) => g.mapNodes((n, at) => [n, Math.round(at.x * 1e6), Math.round(at.y * 1e6)]);
    expect(pos(a)).toEqual(pos(b));
    expect(new Set(a.mapNodes((_, at) => `${Math.round(at.x)}:${Math.round(at.y)}`)).size).toBeGreaterThan(50);
  });

  // A wall-clock budget: other test workers compete for the CPU, so a contended run gets two more tries.
  it("5,000-node graph builds and lays out under 3 s", { retry: 2 }, () => {
    const t0 = performance.now();
    const g = toGraph(buildMemoryGraph(1, 5000));
    layoutForceAtlas(g, 50);
    const elapsed = performance.now() - t0;
    expect(g.order).toBe(5000);
    expect(elapsed).toBeLessThan(3000);
  });
});
