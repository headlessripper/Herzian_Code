import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import type Graph from "graphology";
import { useUi } from "@/store/ui";
import { renderApp, spyOnCall } from "@/test/harness";

const sg = vi.hoisted(() => ({ graphs: [] as unknown[] }));
vi.mock("sigma", () => ({
  default: class {
    constructor(graph: unknown) { sg.graphs.push(graph); }
    on() {}
    refresh() {}
    kill() {}
    setSetting() {}
    getCamera() { return { animatedReset() {} }; }
  },
}));
const lastGraph = () => sg.graphs[sg.graphs.length - 1] as Graph;

async function openCanvas(view: "agents" | "tools" | "memory") {
  renderApp();
  await screen.findAllByText("CSV importer: quoted newlines");
  act(() => useUi.getState().go({ view, sessionId: "csv" }));
}

beforeEach(() => { sg.graphs.length = 0; });

describe("agents canvas", () => {
  it("agents canvas draws the team and unverified entry", async () => {
    await openCanvas("agents");
    expect((await screen.findAllByText("Investigator")).length).toBeGreaterThan(0);
    await waitFor(() => {
      const unv = document.querySelector(".entry.unv");
      expect(unv?.textContent).toContain("read_csv() is iterated lazily in 3 places");
    });
  });

  it("wake calls agents.wake for a resting agent", async () => {
    await openCanvas("agents");
    const wake = spyOnCall("agents.wake");
    fireEvent.click(await screen.findByLabelText("Wake Test runner · csvio"));
    await waitFor(() => expect(wake).toHaveBeenCalledWith({ sessionId: "csv", agentId: "rest-runner" }));
  });
});

describe("tools canvas", () => {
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
    await waitFor(() => expect(sg.graphs.length).toBeGreaterThan(0));
    await waitFor(() => expect(lastGraph().order).toBeGreaterThan(100));
  }
  async function select(text: string) {
    fireEvent.change(screen.getByRole("searchbox", { name: "Search memory" }), { target: { value: text } });
    fireEvent.click(await screen.findByRole("button", { name: new RegExp(`^${text}`) }));
  }

  it("memory filters by source", async () => {
    await openMemory();
    expect(lastGraph().filterNodes((_, a) => a.source === "inferred").length).toBeGreaterThan(0);
    fireEvent.click(screen.getByRole("checkbox", { name: "inferred" }));
    await waitFor(() => expect(lastGraph().filterNodes((_, a) => a.source === "inferred")).toHaveLength(0));
    expect(lastGraph().order).toBeGreaterThan(100);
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
    await waitFor(() => expect(lastGraph().hasNode("m-flask")).toBe(false));
  });

  it("why trail lists three steps for the LF node", async () => {
    await openMemory();
    await select("LF line endings");
    const why = await screen.findByRole("list", { name: "Why Alpha believes this" });
    await waitFor(() => expect(within(why).getAllByRole("listitem")).toHaveLength(3));
    expect(within(why).getByText("Nate said so")).toBeInTheDocument();
  });
});
