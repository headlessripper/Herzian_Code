import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { useUi } from "@/store/ui";
import { renderApp } from "@/test/harness";

vi.mock("sigma", () => ({ default: class { on() {} refresh() {} kill() {} } }));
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
