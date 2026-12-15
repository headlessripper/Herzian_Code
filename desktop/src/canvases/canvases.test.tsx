import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import type { MemNode } from "@/contract/types";
import { useAppearance } from "@/store/settings";
import { useUi } from "@/store/ui";
import { renderApp, spyOnCall } from "@/test/harness";
import { render } from "@testing-library/react";
import { clusterAnchor, isLight, MemoryGraph3D, timeDepth } from "./MemoryGraph3D";

// The 3D memory graph draws with WebGL, which jsdom lacks. The stand-in keeps what the canvas hands it.
type Fg = { data: { nodes: MemNode[]; links: { source: string; target: string }[] }; acc: Record<string, unknown>; camera: unknown[] };
const fg = vi.hoisted(() => ({ all: [] as Fg[] }));
vi.mock("3d-force-graph", () => ({
  default: class {
    s: Fg = { data: { nodes: [], links: [] }, acc: {}, camera: [] };
    constructor() { fg.all.push(this.s); return new Proxy(this, { get: (t, k: string, me) => (k in t ? (t as never)[k] : (...a: unknown[]) => {
      if (k === "graphData") { if (a.length) { t.s.data = a[0] as Fg["data"]; return me; } return t.s.data; }
      if (k === "cameraPosition" && a.length) t.s.camera.push(a);
      if (a.length) { t.s.acc[k] = a[0]; return me; }
      return t.s.acc[k];
    }) }); }
  },
}));
const lastFg = () => fg.all[fg.all.length - 1];
const shownNodes = () => lastFg().data.nodes;

async function openCanvas(view: "agents" | "tools" | "memory") {
  renderApp();
  await screen.findAllByText("CSV importer: quoted newlines");
  act(() => useUi.getState().go({ view, sessionId: "csv" }));
}

beforeEach(() => { fg.all.length = 0; });

describe("agents canvas", () => {
  it("agents canvas draws the team and unverified entry", async () => {
    await openCanvas("agents");
    expect((await screen.findAllByText("Investigator")).length).toBeGreaterThan(0);
    await waitFor(() => {
      const unv = document.querySelector(".entry.unv");
      expect(unv?.textContent).toContain("read_csv() is iterated lazily in 3 places");
    });
  });

  it("the resting ground is its own popup, not a zone parked under the team", async () => {
    await openCanvas("agents");
    expect((await screen.findAllByText("Investigator")).length).toBeGreaterThan(0);
    expect(document.querySelector(".zone")).toBeNull();
    expect(screen.queryByRole("button", { name: "Resting ground" , pressed: false })).toBeNull();   // no longer a tab
    fireEvent.click(await screen.findByRole("button", { name: /Open the resting ground/ }));
    const dlg = await screen.findByRole("dialog", { name: "Resting ground" });
    expect(within(dlg).getByLabelText("Wake Test runner · csvio")).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Resting ground" })).toBeNull());
  });

  it("wake calls agents.wake for a resting agent", async () => {
    await openCanvas("agents");
    const wake = spyOnCall("agents.wake");
    fireEvent.click(await screen.findByRole("button", { name: /Open the resting ground/ }));
    fireEvent.click(await screen.findByLabelText("Wake Test runner · csvio"));
    await waitFor(() => expect(wake).toHaveBeenCalledWith({ sessionId: "csv", agentId: "rest-runner" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Resting ground" })).toBeNull());
  });

  it("an agent is deployed with a job the person gives it, and runs on the team", async () => {
    await openCanvas("agents");
    const dep = spyOnCall("agents.deploy");
    fireEvent.click(await screen.findByRole("button", { name: /Open the resting ground/ }));
    fireEvent.change(await screen.findByLabelText("Job for Test runner · csvio"), { target: { value: "Run the slow tests" } });
    fireEvent.click(screen.getByRole("button", { name: "Deploy Test runner · csvio" }));
    await waitFor(() => expect(dep).toHaveBeenCalledWith({ sessionId: "csv", agentId: "rest-runner", objective: "Run the slow tests" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Resting ground" })).toBeNull());
  });

  it("a new agent is saved with the tools picked for it", async () => {
    await openCanvas("agents");
    const save = spyOnCall("agents.save");
    fireEvent.click(await screen.findByRole("button", { name: /Open the resting ground/ }));
    fireEvent.click(await screen.findByRole("button", { name: "New agent" }));
    fireEvent.change(screen.getByLabelText("Agent name"), { target: { value: "Security reviewer" } });
    fireEvent.click(screen.getByRole("button", { name: "Save agent" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ agent: expect.objectContaining({ role: "Security reviewer", tools: ["read_file", "list_files", "grep"] }) }));
  });
});

describe("tools canvas", () => {
  it("capabilities show what is ready and what is not, with why", async () => {
    await openCanvas("tools");
    fireEvent.click(await screen.findByRole("button", { name: "Capabilities" }));
    const view = await screen.findByLabelText("Capabilities");
    expect(within(view).getByText("vision specialist")).toBeInTheDocument();
    expect(within(view).getByText("disconnected")).toBeInTheDocument();
    expect(within(view).getByText("failed to start")).toBeInTheDocument();
    expect(within(view).getByText("pr-review")).toBeInTheDocument();
    expect(within(view).getByText(/turned off in Settings > Customize > Plugins/)).toBeInTheDocument();
  });

  it("forge shows lifecycle with current stage", async () => {
    await openCanvas("tools");
    fireEvent.click(await screen.findByRole("button", { name: "Forge" }));
    const life = await screen.findByRole("list", { name: "Lifecycle of bench_large_file" });
    const current = within(life).getAllByRole("listitem").find(li => li.getAttribute("aria-current") === "step");
    expect(current?.textContent).toMatch(/tested/i);
    expect(current?.textContent).toContain("2/3");
  });

  it("approve tool needs confirm", async () => {
    await openCanvas("tools");
    const review = spyOnCall("tools.review");
    fireEvent.click(await screen.findByRole("button", { name: "Forge" }));
    fireEvent.click(await screen.findByRole("button", { name: "Approve" }));
    let dlg = screen.getByRole("dialog");
    expect(within(dlg).getByText(/sandbox only/)).toBeInTheDocument();
    fireEvent.click(within(dlg).getByRole("button", { name: "Cancel" }));
    await new Promise(r => setTimeout(r, 30));
    expect(review).not.toHaveBeenCalled();
    fireEvent.click(screen.getByRole("button", { name: "Approve" }));
    dlg = screen.getByRole("dialog");
    fireEvent.click(within(dlg).getByRole("button", { name: "Approve" }));
    await waitFor(() => expect(review).toHaveBeenCalledWith({ toolId: "bench_large_file", verdict: "approve" }));
  });
});

describe("memory canvas", () => {
  async function openMemory() {
    await openCanvas("memory");
    await waitFor(() => expect(fg.all.length).toBeGreaterThan(0));
    await waitFor(() => expect(shownNodes().length).toBeGreaterThan(100));
  }
  async function select(text: string) {
    fireEvent.change(screen.getByRole("searchbox", { name: "Search memory" }), { target: { value: text } });
    fireEvent.click(await screen.findByRole("button", { name: new RegExp(`^${text}`) }));
  }

  it("memory is drawn in 3D and filters by source", async () => {
    await openMemory();
    expect(screen.getByRole("img", { name: "Memory graph in 3D" })).toBeInTheDocument();
    expect(shownNodes().filter(n => n.source === "inferred").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("checkbox", { name: "inferred" }));
    await waitFor(() => expect(shownNodes().filter(n => n.source === "inferred")).toHaveLength(0));
    expect(shownNodes().length).toBeGreaterThan(100);
  });

  it("filtering keeps where the other memories sit", async () => {
    await openMemory();
    const before = shownNodes().find(n => n.id === "m-lf") as MemNode & { x?: number };
    before.x = 42;
    fireEvent.click(screen.getByRole("checkbox", { name: "inferred" }));
    await waitFor(() => expect(shownNodes().filter(n => n.source === "inferred")).toHaveLength(0));
    expect((shownNodes().find(n => n.id === "m-lf") as MemNode & { x?: number }).x).toBe(42);
  });

  it("clicking a node selects it and flies the camera there", async () => {
    await openMemory();
    const node = shownNodes().find(n => n.id === "m-lf")! as MemNode & { x: number; y: number; z: number };
    Object.assign(node, { x: 10, y: 20, z: 30 });
    act(() => (lastFg().acc.onNodeClick as (n: MemNode) => void)(node));
    expect(await screen.findByRole("region", { name: "Details" })).toBeInTheDocument();
    await waitFor(() => expect(lastFg().camera.length).toBeGreaterThan(0));
  });

  it("the inspector shows the details and the connected memories", async () => {
    await openMemory();
    await select("LF line endings");
    const details = await screen.findByRole("region", { name: "Details" });
    for (const term of ["Kind", "Source", "Confidence", "First stored", "Project"]) expect(within(details).getByText(term)).toBeInTheDocument();
    const links = screen.getByRole("list", { name: "Connected memories" });
    const items = within(links).getAllByRole("button");
    expect(items.length).toBeGreaterThan(0);
    const other = items[0].textContent ?? "";
    fireEvent.click(items[0]);
    await waitFor(() => expect(screen.getByRole("heading", { level: 3 }).textContent).toBe(other.split(" · ")[0]));
  });

  it("picking a memory with the inspector folded opens it as an overlay you can close", async () => {
    await openMemory();
    act(() => useUi.getState().toggle("inspector", true));
    expect(screen.queryByRole("complementary", { name: "Inspector" })).toBeNull();
    await select("LF line endings");
    const insp = await screen.findByRole("complementary", { name: "Inspector" });
    expect(insp).toHaveClass("peek");
    fireEvent.click(within(insp).getByRole("button", { name: "Close details" }));
    expect(screen.queryByRole("complementary", { name: "Inspector" })).toBeNull();
  });

  it("the selected memory's links light up", async () => {
    await openMemory();
    await select("LF line endings");
    await screen.findByRole("region", { name: "Details" });
    const width = lastFg().acc.linkWidth as (l: { source: MemNode | string; target: MemNode | string }) => number;
    const touching = lastFg().data.links.find(l => [l.source, l.target].some(e => (typeof e === "string" ? e : (e as MemNode).id) === "m-lf"))!;
    const other = lastFg().data.links.find(l => ![l.source, l.target].some(e => (typeof e === "string" ? e : (e as MemNode).id) === "m-lf"))!;
    expect(width(touching)).toBeGreaterThan(width(other));
  });

  it("hovering a node shows its details, escaped", async () => {
    await openMemory();
    const label = lastFg().acc.nodeLabel as (n: MemNode) => string;
    const html = label({ id: "x", label: "<b>x</b>", kind: "fact", source: "told", strength: 0.5, stale: false, born: "2026-10-01" });
    expect(html).toContain("&lt;b&gt;x&lt;/b&gt;");
    expect(html).toContain("told");
  });

  it("forget needs confirm and removes the node", async () => {
    await openMemory();
    const forget = spyOnCall("memory.forget");
    await select("web UI on Flask");
    fireEvent.click(screen.getByRole("button", { name: "Forget it" }));
    const dlg = screen.getByRole("dialog");
    expect(forget).not.toHaveBeenCalled();
    fireEvent.click(within(dlg).getByRole("button", { name: "Forget" }));
    await waitFor(() => expect(forget).toHaveBeenCalledWith({ nodeId: "m-flask" }));
    await waitFor(() => expect(shownNodes().some(n => n.id === "m-flask")).toBe(false));
  });

  it("why trail lists three steps for the LF node", async () => {
    await openMemory();
    await select("LF line endings");
    const why = await screen.findByRole("list", { name: "Why Alpha believes this" });
    await waitFor(() => expect(within(why).getAllByRole("listitem")).toHaveLength(3));
    expect(within(why).getByText("Nate said so")).toBeInTheDocument();
  });

  it("threads are white on dark themes and dark on Paper", async () => {
    const root = document.documentElement;
    root.style.setProperty("--text", "#f4f1ea");
    await openMemory();
    const color = () => (lastFg().acc.linkColor as (l?: unknown) => string)({ source: "a", target: "b" });
    await waitFor(() => expect(color()).toBe("#f4f1ea"));
    root.style.setProperty("--text", "#1c1a17");
    act(() => useAppearance.getState().update({ theme: "paper" }));
    await waitFor(() => expect(color()).toBe("#1c1a17"));
    root.style.removeProperty("--text");
  });

  const labelOf = (id: string) => document.querySelectorAll<HTMLElement>(`.mem3d-labels .mem-label[data-id="${id}"]`);

  it("labels show from the start on the strongest memories, and on the selected one's neighbourhood", async () => {
    await openMemory();
    const nodes = shownNodes();
    const strongest = [...nodes].sort((a, b) => b.strength - a.strength)[0];
    const weakest = [...nodes].sort((a, b) => a.strength - b.strength)[0];
    await waitFor(() => expect(labelOf(strongest.id)).toHaveLength(1));
    expect(labelOf(strongest.id)[0].textContent).toBe(strongest.label.length > 32 ? strongest.label.slice(0, 31) + "…" : strongest.label);
    expect(labelOf(weakest.id)).toHaveLength(0);
    act(() => (lastFg().acc.onNodeClick as (n: MemNode) => void)(weakest));
    await waitFor(() => expect(labelOf(weakest.id)).toHaveLength(1));
  });

  it("each memory has one label at most, however often the graph restyles", async () => {
    await openMemory();
    const strongest = [...shownNodes()].sort((a, b) => b.strength - a.strength)[0];
    await waitFor(() => expect(labelOf(strongest.id)).toHaveLength(1));
    for (const h of ["Contradicted", "Changed by sleep", "Recalled now"]) fireEvent.click(screen.getByRole("button", { name: h }));
    fireEvent.click(screen.getByRole("checkbox", { name: "inferred" }));
    fireEvent.click(screen.getByRole("checkbox", { name: "inferred" }));
    await waitFor(() => expect(labelOf(strongest.id)).toHaveLength(1));
    const ids = [...document.querySelectorAll<HTMLElement>(".mem3d-labels .mem-label")].map(e => e.dataset.id);
    expect(new Set(ids).size).toBe(ids.length);
  });

  it("with a memory selected, the other threads step back", async () => {
    await openMemory();
    await select("LF line endings");
    await screen.findByRole("region", { name: "Details" });
    const color = lastFg().acc.linkColor as (l: { source: MemNode | string; target: MemNode | string }) => string;
    const touches = (l: { source: MemNode | string; target: MemNode | string }) => [l.source, l.target].some(e => (typeof e === "string" ? e : e.id) === "m-lf");
    const near = lastFg().data.links.find(touches)!, far = lastFg().data.links.find(l => !touches(l))!;
    expect(color(near)).not.toBe(color(far));
  });

  it("layouts: Clusters and Time add a pulling force, Web takes it away", async () => {
    await openMemory();
    fireEvent.click(screen.getByRole("button", { name: "Clusters" }));
    await waitFor(() => expect(typeof lastFg().acc.d3Force).toBe("string"));
    expect(screen.getByRole("img", { name: "Memory graph in 3D" }).dataset.layout).toBe("clusters");
    fireEvent.click(screen.getByRole("button", { name: "Time" }));
    await waitFor(() => expect(screen.getByRole("img", { name: "Memory graph in 3D" }).dataset.layout).toBe("time"));
    fireEvent.click(screen.getByRole("button", { name: "Web" }));
    await waitFor(() => expect(screen.getByRole("img", { name: "Memory graph in 3D" }).dataset.layout).toBe("web"));
  });

  it("each kind gets its own place, and time runs oldest-back to newest-front", () => {
    const a = clusterAnchor("person", 100), b = clusterAnchor("fact", 100);
    expect(Math.hypot(a.x - b.x, a.z - b.z)).toBeGreaterThan(50);
    const d = timeDepth([
      { id: "old", label: "", kind: "fact", source: "told", strength: 1, stale: false, born: "2026-01-01" },
      { id: "mid", label: "", kind: "fact", source: "told", strength: 1, stale: false, born: "2026-06-01" },
      { id: "new", label: "", kind: "fact", source: "told", strength: 1, stale: false, born: "2026-11-01" },
    ], 600);
    expect([d.get("old"), d.get("mid"), d.get("new")]).toEqual([-300, 0, 300]);
  });

  it("the at-a-glance card counts kinds and filters by one when clicked", async () => {
    await openMemory();
    const card = screen.getByRole("complementary", { name: "Memory at a glance" });
    const fact = within(card).getByRole("button", { name: /^fact/ });
    fireEvent.click(fact);
    await waitFor(() => expect(shownNodes().every(n => n.kind === "fact")).toBe(true));
    expect((screen.getByRole("combobox", { name: "Kind" }) as HTMLSelectElement).value).toBe("fact");
  });

  it("a graph of thousands of memories draws lighter: coarse spheres, no particles", async () => {
    const many: MemNode[] = Array.from({ length: 5000 }, (_, i) => ({ id: `n${i}`, label: `memory ${i}`, kind: "fact", source: "told", strength: (i % 100) / 100, stale: false, born: "2026-10-01" }));
    const edges = many.slice(1).map((n, i) => ({ a: many[i].id, b: n.id }));
    render(<MemoryGraph3D nodes={many} edges={edges} sel="n1" recalled={new Set(["n1", "n2"])} highlight="recalled" onSelect={() => {}} />);
    await waitFor(() => expect(shownNodes()).toHaveLength(5000));
    expect(lastFg().acc.nodeResolution as number).toBeLessThanOrEqual(8);
    const particles = lastFg().acc.linkDirectionalParticles as (l: { source: string; target: string }) => number;
    expect(particles({ source: "n1", target: "n2" })).toBe(0);
  });
});

test("a light theme is told from a dark one, so glow (which adds light) stays off where it would wash memories out", () => {
  expect(isLight("#F7F3EC")).toBe(true);
  expect(isLight("rgb(250, 248, 240)")).toBe(true);
  expect(isLight("#0b0b0d")).toBe(false);
  expect(isLight("rgb(20, 20, 22)")).toBe(false);
  expect(isLight("")).toBe(false);
});
