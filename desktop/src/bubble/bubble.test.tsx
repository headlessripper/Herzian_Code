import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import type { Mission, SessionSummary } from "@/contract/types";
import { useUi } from "@/store/ui";
import { renderApp, spyOnCall } from "@/test/harness";
import { ringState } from "./ring";

const nat = vi.hoisted(() => ({
  downloadStart: vi.fn(async () => "C:\\Users\\nate\\Downloads\\x.whl"),
  foldersSetAccess: vi.fn(async () => []),
}));
vi.mock("@/native/downloads", () => ({
  downloadStart: nat.downloadStart, downloadCancel: vi.fn(), downloadReveal: vi.fn(), downloadOpen: vi.fn(),
}));
vi.mock("@/native/folders", () => ({
  foldersList: vi.fn(async () => [{ path: "C:\\code\\csvio", access: "edit", pinned: false }]),
  foldersAdd: vi.fn(async () => []), foldersSetAccess: nat.foldersSetAccess, foldersRemove: vi.fn(async () => []), foldersPin: vi.fn(async () => []),
}));
vi.mock("@/native/hw", async orig => ({
  ...(await orig<typeof import("@/native/hw")>()),
  bridgeHardware: vi.fn(async () => ({
    host: "Legion", cpu: { name: "i7-13650HX", cores: 14, threads: 20 }, ramMb: 32768,
    gpus: [{ name: "NVIDIA GeForce RTX 4060 Laptop GPU", vramMb: 8188, usedMb: 6348, topProcess: "llama-server" }],
    disks: [{ mount: "C:\\", freeMb: 421888 }],
  })),
}));
vi.mock("@/native/awake", () => ({ keepAwake: vi.fn(async () => true), onAwakeReleased: () => () => {} }));

beforeEach(() => { nat.downloadStart.mockClear(); nat.foldersSetAccess.mockClear(); });

const summary = (id: string, status: SessionSummary["status"]): SessionSummary =>
  ({ id, title: id, project: "p", status, pinned: false, archived: false, updatedAt: "", elapsed: "", group: "Today" });
const mission = (current: number, steps: number) => ({ plan: { current, steps: Array.from({ length: steps }, (_, i) => `s${i}`) } }) as unknown as Mission;

describe("ring", () => {
  it("ring is waiting when any session waits, with count badge", () => {
    const r = ringState([summary("a", "running"), summary("b", "waiting"), summary("c", "failed"), summary("d", "waiting")], { a: mission(1, 4) });
    expect(r).toEqual({ kind: "waiting", count: 2 });
  });
  it("ring progress is plan.current/steps", () => {
    expect(ringState([summary("a", "running"), summary("b", "done")], { a: mission(3, 4) })).toEqual({ kind: "working", progress: 0.75 });
    expect(ringState([summary("c", "failed"), summary("a", "running")], {})).toEqual({ kind: "error" });
    expect(ringState([summary("b", "done")], {})).toEqual({ kind: "done" });
    expect(ringState([], {})).toEqual({ kind: "idle" });
  });
});

async function openPanel(panel: "pc" | "downloads" | "bridge" | "tasks", label: string) {
  renderApp();
  await screen.findAllByText("CSV importer: quoted newlines");
  act(() => useUi.getState().set({ panel }));
  return screen.findByRole("dialog", { name: label });
}

describe("panels", () => {
  it("download starts only after Allow", async () => {
    const dlg = await openPanel("downloads", "Downloads");
    const answer = spyOnCall("downloads.answer");
    const row = (await within(dlg).findByText("pytest-benchmark 5.1.0")).closest("[data-download]") as HTMLElement;
    expect(nat.downloadStart).not.toHaveBeenCalled();
    fireEvent.click(within(row).getByRole("button", { name: "Allow" }));
    await waitFor(() => expect(answer).toHaveBeenCalledWith({ id: "d-bench", allow: true }));
    await waitFor(() => expect(nat.downloadStart).toHaveBeenCalledTimes(1));
    expect(nat.downloadStart.mock.calls[0].slice(0, 3)).toEqual(["d-bench", "https://files.pythonhosted.org/packages/pytest_benchmark-5.1.0-py3-none-any.whl", "pytest-benchmark 5.1.0"]);
  });

  it("a finished download keeps Open and Show after the panel closes and opens again", async () => {
    nat.downloadStart.mockImplementationOnce((async (_id: string, _url: string, _name: string, on: (e: object) => void) => {
      on({ event: "started", total: 10 }); on({ event: "finished", received: 10, path: "C:/Users/nate/Downloads/x.whl" });
      return "C:/Users/nate/Downloads/x.whl";
    }) as never);
    const dlg = await openPanel("downloads", "Downloads");
    const row = (await within(dlg).findByText("pytest-benchmark 5.1.0")).closest("[data-download]") as HTMLElement;
    fireEvent.click(within(row).getByRole("button", { name: "Allow" }));
    await within(dlg).findByRole("button", { name: "Open" });
    act(() => useUi.getState().set({ panel: null }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Downloads" })).toBeNull());
    act(() => useUi.getState().set({ panel: "downloads" }));
    const again = await screen.findByRole("dialog", { name: "Downloads" });
    expect(await within(again).findByRole("button", { name: "Open" })).toBeInTheDocument();
  });

  it("Run access asks first", async () => {
    const dlg = await openPanel("pc", "This PC");
    const select = await within(dlg).findByRole("combobox", { name: "Access for csvio" });
    fireEvent.change(select, { target: { value: "run" } });
    const confirm = await screen.findByRole("dialog", { name: /run commands in csvio/i });
    expect(nat.foldersSetAccess).not.toHaveBeenCalled();
    fireEvent.click(within(confirm).getByRole("button", { name: "Allow running" }));
    await waitFor(() => expect(nat.foldersSetAccess).toHaveBeenCalledWith("C:\\code\\csvio", "run"));
  });

  it("system settings row has no switch", async () => {
    const dlg = await openPanel("bridge", "Bridge");
    expect(await within(dlg).findByText("RTX 4060 · 8 GB")).toBeInTheDocument();
    const row = within(dlg).getByText("Change system settings").closest(".li") as HTMLElement;
    expect(within(row).queryByRole("switch")).toBeNull();
    expect(within(row).getByText("never; Alpha tells you how")).toBeInTheDocument();
    expect(within(dlg).getByRole("switch", { name: "Keep awake" })).toBeInTheDocument();
  });

  it("tasks panel answers by opening the waiting session", async () => {
    const dlg = await openPanel("tasks", "Tasks");
    fireEvent.click(await within(dlg).findByRole("button", { name: "Answer Upgrade httpx to 0.28" }));
    expect(useUi.getState().route).toEqual({ view: "session", id: "httpx" });
  });
});
