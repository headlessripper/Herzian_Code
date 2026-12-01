import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useUi } from "@/store/ui";
import { renderApp, spyOnCall, transport } from "@/test/harness";

test("sidebar groups sessions like the board", async () => {
  renderApp();
  const pinned = await screen.findByRole("region", { name: "Pinned" });
  expect(within(pinned).getByText("CSV importer: quoted newlines")).toBeInTheDocument();
  expect(within(pinned).getByText("Upgrade httpx to 0.28")).toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "Today" })).getByText("Port the bridge to macOS")).toBeInTheDocument();
  expect(within(screen.getByRole("region", { name: "This week" })).getByText("Memory soak, 90 days")).toBeInTheDocument();
  expect(screen.getByRole("region", { name: "Alpha suggests" })).toHaveTextContent("Prune 6 stale worktrees");
});

test("status dots follow the session status", async () => {
  renderApp();
  const row = (await screen.findByText("Port the bridge to macOS")).closest(".si")!;
  expect(row.querySelector(".dot")).toHaveClass("fail");
});

test("opens on the running session", async () => {
  renderApp();
  await waitFor(() => expect(useUi.getState().route).toEqual({ view: "session", id: "csv" }));
});

test("Ctrl K focuses search and filters", async () => {
  const user = userEvent.setup();
  renderApp();
  await screen.findByRole("region", { name: "Pinned" });
  await user.keyboard("{Control>}k{/Control}");
  const box = screen.getByRole("searchbox", { name: "Find a session" });
  expect(box).toHaveFocus();
  await user.type(box, "httpx");
  expect(screen.getByText("Upgrade httpx to 0.28")).toBeInTheDocument();
  expect(screen.queryByText("Memory soak, 90 days")).toBeNull();
});

test("rail switches to Agents route", async () => {
  const user = userEvent.setup();
  renderApp();
  await screen.findByRole("region", { name: "Pinned" });
  await user.click(screen.getByRole("button", { name: "Agents" }));
  expect(useUi.getState().route.view).toBe("agents");
});

test("banner shows when disconnected", async () => {
  renderApp();
  await screen.findByRole("region", { name: "Pinned" });
  act(() => transport.setState("closed"));
  expect(await screen.findByText("Herzian Code isn't running. Retrying…")).toBeInTheDocument();
  act(() => transport.setState("open"));
  await waitFor(() => expect(screen.queryByText("Herzian Code isn't running. Retrying…")).toBeNull());
});

test("delete asks first", async () => {
  const user = userEvent.setup();
  renderApp();
  const row = await screen.findByText("Flaky test in test_people");
  const spy = spyOnCall("session.delete");
  await user.pointer({ keys: "[MouseRight]", target: row });
  await user.click(screen.getByRole("menuitem", { name: "Delete" }));
  const dialog = screen.getByRole("dialog");
  expect(dialog).toHaveTextContent("Delete this session?");
  await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(spy).not.toHaveBeenCalled();
  expect(screen.getByText("Flaky test in test_people")).toBeInTheDocument();
});

test("delete after confirm removes the row", async () => {
  const user = userEvent.setup();
  renderApp();
  const row = await screen.findByText("Flaky test in test_people");
  await user.pointer({ keys: "[MouseRight]", target: row });
  await user.click(screen.getByRole("menuitem", { name: "Delete" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Delete" }));
  await waitFor(() => expect(screen.queryByText("Flaky test in test_people")).toBeNull());
});

test("pin from the context menu moves the row to Pinned", async () => {
  const user = userEvent.setup();
  renderApp();
  const row = await screen.findByText("Proof run: harder claims");
  await user.pointer({ keys: "[MouseRight]", target: row });
  await user.click(screen.getByRole("menuitem", { name: "Pin" }));
  await waitFor(() => expect(within(screen.getByRole("region", { name: "Pinned" })).getByText("Proof run: harder claims")).toBeInTheDocument());
});

test("accepting a proposal starts a session", async () => {
  const user = userEvent.setup();
  renderApp();
  await screen.findByRole("region", { name: "Alpha suggests" });
  await user.click(screen.getByRole("button", { name: "Start Prune 6 stale worktrees" }));
  await waitFor(() => expect(screen.queryByRole("region", { name: "Alpha suggests" })).toBeNull());
  expect(useUi.getState().route.view).toBe("session");
});

test("tools rail shows a pip while a trial tool awaits review", async () => {
  renderApp();
  const tools = await screen.findByRole("button", { name: "Tools" });
  await waitFor(() => expect(tools.querySelector(".pip")).not.toBeNull());
});

test("the bell lists what Alpha told you and opens its session", async () => {
  const user = userEvent.setup();
  const { openSession } = await import("@/test/harness");
  const { applyEvent } = await import("@/store/events");
  await openSession("csv");
  act(() => applyEvent({ type: "notify", sessionId: "csv", title: "Alpha needs your permission", body: "run_command: uv pip install x" }));
  const bell = screen.getByRole("button", { name: /Notifications/ });
  expect(bell).toHaveAccessibleName("Notifications, 1 unread");
  await user.click(bell);
  const menu = screen.getByRole("menu", { name: "Notifications" });
  expect(within(menu).getByText("run_command: uv pip install x")).toBeInTheDocument();
  await user.click(within(menu).getByRole("menuitem", { name: /Alpha needs your permission/ }));
  expect(useUi.getState().route).toMatchObject({ view: "session", id: "csv" });
  expect(screen.getByRole("button", { name: "Notifications" })).toBeInTheDocument();
});

test("with no sessions yet (a fresh install), Memory, Tools and Agents still open", async () => {
  const { useSessions } = await import("@/store/sessions");
  renderApp();
  await screen.findAllByText("CSV importer: quoted newlines");
  act(() => { useSessions.setState({ list: [], open: {} }); useUi.getState().go({ view: "new" }); });
  for (const name of ["Memory", "Tools", "Agents"]) {
    fireEvent.click(screen.getByRole("button", { name }));
    await waitFor(() => expect(useUi.getState().route.view).toBe(name.toLowerCase()));
  }
  expect(await screen.findByText(/Agents appear here when Alpha works on a job/)).toBeInTheDocument();
});
