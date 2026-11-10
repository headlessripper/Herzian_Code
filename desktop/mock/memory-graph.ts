import type { MemGraph, MemKind, MemNode, MemSource, WhyStep } from "../src/contract/types";

// The named nodes of the Memory board; the rest of the graph is generated around them.
export const NAMED: MemNode[] = [
  { id: "m-nate", label: "Nate", kind: "person", source: "lived", strength: 1, stale: false, born: "2026-09-02" },
  { id: "m-proj", label: "Alpha_Project", kind: "project", source: "lived", strength: 0.95, stale: false, born: "2026-09-02", project: "Alpha_Project" },
  { id: "m-terse", label: "prefers terse reports", kind: "fact", source: "told", strength: 0.9, stale: false, born: "2026-09-14" },
  { id: "m-just", label: "said \u201cjust implement\u201d", kind: "episode", source: "lived", strength: 0.7, stale: false, born: "2026-10-01" },
  { id: "m-aretlyx", label: "Aretlyx is his SaaS", kind: "fact", source: "told", strength: 0.85, stale: false, born: "2026-09-20" },
  { id: "m-laptops", label: "two laptops: Legion, Dell", kind: "fact", source: "told", strength: 0.88, stale: false, born: "2026-10-05" },
  {
    id: "m-lf", label: "LF line endings; check git diff --stat before committing", kind: "procedure", source: "lived",
    strength: 0.94, stale: false, born: "2026-10-02", project: "Alpha_Project", changedBySleep: true,
    recalledAtStep: 12, decay: "decays slowly",
    history: [
      { when: "Oct 2", text: "learned from Nate" },
      { when: "Oct 9", text: "strengthened by a mistake it made" },
      { when: "Nov 4", text: "sleep merged it with \u201cpass newline=\\n\u201d" },
    ],
  },
  { id: "m-proof", label: "Proof runs need the cortex up", kind: "procedure", source: "lived", strength: 0.8, stale: false, born: "2026-10-20", project: "Alpha_Project" },
  { id: "m-env", label: "every tunable lives in .env", kind: "fact", source: "read", strength: 0.9, stale: false, born: "2026-09-05", project: "Alpha_Project" },
  { id: "m-qwen", label: "Qwen3.5-9B on llama-server :8080", kind: "fact", source: "read", strength: 0.75, stale: false, born: "2026-10-12" },
  { id: "m-flask", label: "web UI on Flask", kind: "fact", source: "inferred", strength: 0.3, stale: true, born: "2026-09-10", contradicted: true },
  { id: "m-tests", label: "procedure: run tests/io first", kind: "procedure", source: "lived", strength: 0.82, stale: false, born: "2026-11-10", project: "csvio" },
];

export const WHY: Record<string, WhyStep[]> = {
  "m-lf": [
    { text: "Nate said so", source: "told", where: "CLAUDE.md", when: "Oct 2" },
    { text: "A commit rewrote 40 files as CRLF", source: "lived", where: "\u201cPhase 9 battery\u201d \u00b7 caught by diff --stat", when: "Oct 9" },
    { text: "Reviewer confirmed it twice", source: "lived", where: "promoted at sleep", when: "Nov 4" },
  ],
};

const KINDS: MemKind[] = ["fact", "episode", "decision", "procedure", "person", "project"];
const SOURCES: MemSource[] = ["lived", "told", "read", "inferred"];
const PROJECTS = ["Alpha_Project", "csvio", "Reclip"];
const WORDS = ["parser", "worktree", "budget", "tokenizer", "sleep", "cortex", "recall", "bridge", "diff", "schema",
  "proof", "battery", "people", "goal", "decision", "forge", "httpx", "pytest", "ruff", "graph", "ollama", "theme"];

/** mulberry32: a small seeded generator, so the same seed draws the same graph. */
function rng(seed: number) {
  let a = seed >>> 0;
  return () => {
    a = (a + 0x6d2b79f5) >>> 0;
    let t = a;
    t = Math.imul(t ^ (t >>> 15), t | 1);
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61);
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
  };
}

export function buildMemoryGraph(seed: number, n: number): MemGraph {
  const r = rng(seed);
  const pick = <T,>(xs: T[]) => xs[Math.floor(r() * xs.length)];
  const nodes: MemNode[] = NAMED.slice(0, Math.min(n, NAMED.length)).map(x => ({ ...x }));
  for (let i = nodes.length; i < n; i++) {
    const day = 1 + Math.floor(r() * 70);
    const born = new Date(Date.UTC(2026, 8, 1) + day * 86400000).toISOString().slice(0, 10);
    nodes.push({
      id: `m-${i}`,
      label: `${pick(WORDS)} ${pick(WORDS)}`,
      kind: pick(KINDS),
      source: SOURCES[i % SOURCES.length],
      strength: Math.round((0.2 + r() * 0.8) * 100) / 100,
      stale: r() < 0.08,
      project: pick(PROJECTS),
      born,
    });
  }
  const edges: MemGraph["edges"] = [];
  const named = Math.min(n, NAMED.length);
  for (let i = 1; i < named; i++) edges.push({ a: "m-nate", b: nodes[i].id });
  for (let i = named; i < n; i++) {
    const j = Math.floor(r() * i);
    edges.push({ a: nodes[i].id, b: nodes[j].id });
    if (r() < 0.3) edges.push({ a: nodes[i].id, b: nodes[Math.floor(r() * i)].id });
  }
  return { nodes, edges, asOf: "2026-11-04" };
}
