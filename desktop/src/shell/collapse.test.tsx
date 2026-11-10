import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { useUi } from "@/store/ui";
import { renderApp } from "@/test/harness";

vi.mock("3d-force-graph", () => ({ default: class { constructor() { return new Proxy(this, { get: (t, k, me) => (k in t ? (t as never)[k] : () => me) }); } } }));
beforeEach(() => { try { localStorage.clear(); } catch { /* none */ } });

test("sessions sidebar collapses, expands, and remembers", async () => {
  renderApp();
  await screen.findByRole("region", { name: "Pinned" });
  fireEvent.click(screen.getByRole("button", { name: "Collapse sessions" }));
  expect(screen.queryByRole("complementary", { name: "Sessions" })).toBeNull();
  expect(JSON.parse(localStorage.getItem("alpha-code-collapsed")!)).toMatchObject({ sidebar: true });
  fireEvent.click(screen.getByRole("button", { name: "Expand sessions" }));
  expect(await screen.findByRole("complementary", { name: "Sessions" })).toBeInTheDocument();
});

test("Ctrl B toggles the sessions sidebar", async () => {
  renderApp();
  await screen.findByRole("region", { name: "Pinned" });
  fireEvent.keyDown(window, { key: "b", ctrlKey: true });
  expect(screen.getByRole("button", { name: "Expand sessions" })).toBeInTheDocument();
});

test("pane dock collapses to a strip whose icons reopen a pane", async () => {
  renderApp();
  await waitFor(() => expect(useUi.getState().route).toEqual({ view: "session", id: "csv" }));
  fireEvent.click(await screen.findByRole("button", { name: "Collapse panes" }));
  expect(screen.queryByRole("region", { name: "Terminal pane" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Open Changes" }));
  expect(await screen.findByRole("region", { name: "Changes pane" })).toBeInTheDocument();
  expect(useUi.getState().collapsed.dock).toBe(false);
});

test("canvas inspector collapses and expands", async () => {
  renderApp();
  await screen.findAllByText("CSV importer: quoted newlines");
  act(() => useUi.getState().go({ view: "tools", sessionId: "csv" }));
  await screen.findByRole("complementary", { name: "Inspector" });
  fireEvent.click(screen.getByRole("button", { name: "Collapse inspector" }));
  expect(screen.queryByRole("complementary", { name: "Inspector" })).toBeNull();
  fireEvent.click(screen.getByRole("button", { name: "Expand inspector" }));
  expect(await screen.findByRole("complementary", { name: "Inspector" })).toBeInTheDocument();
});

function resize(w: number) {
  act(() => { window.innerWidth = w; window.dispatchEvent(new Event("resize")); });
}

test("side panels fold on a narrow window and come back when it widens", async () => {
  renderApp();
  await waitFor(() => expect(useUi.getState().route).toEqual({ view: "session", id: "csv" }));
  resize(900);
  expect(useUi.getState().collapsed).toMatchObject({ sidebar: true, dock: true });
  expect(screen.getByRole("button", { name: "Expand sessions" })).toBeInTheDocument();
  resize(1600);
  expect(useUi.getState().collapsed).toMatchObject({ sidebar: false, dock: false });
  expect(await screen.findByRole("complementary", { name: "Sessions" })).toBeInTheDocument();
});

test("a panel Nate folds stays folded while the window stays wide", async () => {
  renderApp();
  await screen.findByRole("region", { name: "Pinned" });
  fireEvent.click(screen.getByRole("button", { name: "Collapse sessions" }));
  resize(1500);
  resize(1700);
  expect(useUi.getState().collapsed.sidebar).toBe(true);
});

test("Nate can open a panel the narrow window folded", async () => {
  renderApp();
  await screen.findByRole("region", { name: "Pinned" });
  resize(900);
  fireEvent.click(screen.getByRole("button", { name: "Expand sessions" }));
  resize(950);
  expect(useUi.getState().collapsed.sidebar).toBe(false);
});

test("selecting something opens a folded inspector, and it folds again after", async () => {
  renderApp();
  await screen.findAllByText("CSV importer: quoted newlines");
  act(() => useUi.getState().go({ view: "tools", sessionId: "csv" }));
  fireEvent.click(await screen.findByRole("button", { name: "Collapse inspector" }));
  expect(screen.queryByRole("complementary", { name: "Inspector" })).toBeNull();
  const node = document.querySelector("[data-tool]") as HTMLElement;
  fireEvent.click(node);
  expect(await screen.findByRole("complementary", { name: "Inspector" })).toBeInTheDocument();
  fireEvent.keyDown(window, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("complementary", { name: "Inspector" })).toBeNull());
});

test("Ctrl Shift B folds the right-hand panel of the page", async () => {
  renderApp();
  await waitFor(() => expect(useUi.getState().route).toEqual({ view: "session", id: "csv" }));
  fireEvent.keyDown(window, { key: "B", ctrlKey: true, shiftKey: true });
  expect(useUi.getState().collapsed.dock).toBe(true);
  act(() => useUi.getState().go({ view: "agents", sessionId: "csv" }));
  fireEvent.keyDown(window, { key: "B", ctrlKey: true, shiftKey: true });
  expect(useUi.getState().collapsed.inspector).toBe(true);
});

test("every side panel has an edge grip that folds it", async () => {
  renderApp();
  await waitFor(() => expect(useUi.getState().route).toEqual({ view: "session", id: "csv" }));
  await screen.findByRole("complementary", { name: "Sessions" });
  fireEvent.click(document.querySelector(".edge-grip[data-panel='sidebar']")!);
  expect(useUi.getState().collapsed.sidebar).toBe(true);
  fireEvent.click(document.querySelector(".edge-grip[data-panel='dock']")!);
  expect(useUi.getState().collapsed.dock).toBe(true);
});
