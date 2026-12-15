import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { renderApp, spyOnCall } from "@/test/harness";
import { useUi } from "@/store/ui";
import { useSettings } from "@/store/settings";
import { SETTINGS } from "./schema";
import { settingsDefaults } from "../../mock/scenario";

const TABS = ["Profile", "Code", "Voice", "Notifications", "Capabilities", "Your Alpha", "Customize", "Developer", "Environment", "Updates", "Appearance"];

async function openSettings(tab: "code" | "notifications" | "capabilities" | "alpha" | "customize" | "developer" | "environment" | "appearance" = "code") {
  renderApp();
  await screen.findAllByText("CSV importer: quoted newlines");
  act(() => useUi.getState().set({ settingsTab: tab }));
  return screen.findByRole("dialog", { name: "Settings" });
}

test("the tabs in board order", async () => {
  const dlg = await openSettings();
  const nav = within(dlg).getByRole("navigation", { name: "Settings sections" });
  expect(within(nav).getAllByRole("button").map(b => b.textContent?.trim())).toEqual(TABS);
});

test("bypass toggle asks with the warning and Cancel leaves it off", async () => {
  const dlg = await openSettings("code");
  await waitFor(() => expect(useSettings.getState().loaded).toBe(true));
  const set = spyOnCall("settings.set");
  fireEvent.click(within(dlg).getByRole("switch", { name: "Allow bypass permissions mode" }));
  const ask = await screen.findByRole("dialog", { name: "Allow bypass permissions mode?" });
  expect(within(ask).getByText(/without asking/)).toBeInTheDocument();
  fireEvent.click(within(ask).getByRole("button", { name: "Cancel" }));
  expect(set).not.toHaveBeenCalled();
  expect(within(dlg).getByRole("switch", { name: "Allow bypass permissions mode" })).toHaveAttribute("aria-checked", "false");
});

test("backend cannot widen a permission setting", async () => {
  await openSettings();
  act(() => useSettings.setState({ values: { "code.allowBypass": false } }));
  act(() => useSettings.getState().apply({ type: "settings.changed", key: "code.allowBypass", value: true }));
  expect(useSettings.getState().values["code.allowBypass"]).toBe(false);
  expect(screen.getByText("Alpha tried to change a permission setting; it was ignored")).toBeInTheDocument();
});

test("backend may narrow a permission setting", async () => {
  await openSettings();
  act(() => useSettings.setState({ values: { "code.allowBypass": true, "code.allowedSites": ["a.com", "b.com"] } }));
  act(() => useSettings.getState().apply({ type: "settings.changed", key: "code.allowBypass", value: false }));
  act(() => useSettings.getState().apply({ type: "settings.changed", key: "code.allowedSites", value: ["a.com"] }));
  expect(useSettings.getState().values["code.allowBypass"]).toBe(false);
  expect(useSettings.getState().values["code.allowedSites"]).toEqual(["a.com"]);
  expect(screen.queryByText("Alpha tried to change a permission setting; it was ignored")).toBeNull();
});

test("the backend cannot widen through an unknown value, an inverse setting, or a locked row", async () => {
  await openSettings();
  const start = { "code.permissionMode": "default", "code.worktree": true, "code.alwaysAsk": ["git push", "rm"],
    "capabilities.systemSettings": false, "capabilities.webLearning": false, "capabilities.forge": false };
  act(() => useSettings.setState({ values: { ...start } }));
  const tries: [string, unknown][] = [["code.permissionMode", "bypass"], ["code.worktree", false], ["code.alwaysAsk", ["git push"]],
    ["capabilities.systemSettings", true], ["capabilities.webLearning", true], ["capabilities.forge", true]];
  for (const [key, value] of tries) act(() => useSettings.getState().apply({ type: "settings.changed", key, value: value as never }));
  expect(useSettings.getState().values).toEqual(start);
});

test("the backend may still narrow those", async () => {
  await openSettings();
  act(() => useSettings.setState({ values: { "code.worktree": false, "code.alwaysAsk": ["git push"], "capabilities.webLearning": true } }));
  act(() => useSettings.getState().apply({ type: "settings.changed", key: "code.worktree", value: true }));
  act(() => useSettings.getState().apply({ type: "settings.changed", key: "code.alwaysAsk", value: ["git push", "rm"] }));
  act(() => useSettings.getState().apply({ type: "settings.changed", key: "capabilities.webLearning", value: false }));
  expect(useSettings.getState().values).toEqual({ "code.worktree": true, "code.alwaysAsk": ["git push", "rm"], "capabilities.webLearning": false });
});

test("a widening set needs confirmation", async () => {
  await openSettings();
  await waitFor(() => expect(useSettings.getState().loaded).toBe(true));
  const { client } = await import("@/test/harness");
  await expect(useSettings.getState().set(client, "code.prAuto", true)).rejects.toThrow();
  await useSettings.getState().set(client, "code.prAuto", true, true);
  expect(useSettings.getState().values["code.prAuto"]).toBe(true);
});

test("identity is read-only", async () => {
  const dlg = await openSettings("alpha");
  const block = await within(dlg).findByRole("region", { name: "Alpha's identity" });
  expect(await within(block).findByText("Alpha's own")).toBeInTheDocument();
  expect(within(block).queryAllByRole("textbox")).toHaveLength(0);
  expect(block.querySelectorAll("input,textarea,select")).toHaveLength(0);
});

test("import stores what comes in as told", async () => {
  const dlg = await openSettings("alpha");
  const imp = spyOnCall("memory.import");
  fireEvent.click(within(dlg).getByRole("button", { name: "Import" }));
  fireEvent.change(screen.getByRole("textbox", { name: "Paste a memory export from another AI" }), { target: { value: "- likes tea" } });
  fireEvent.click(screen.getByRole("button", { name: "Import memory" }));
  await waitFor(() => expect(imp).toHaveBeenCalledWith(expect.objectContaining({ text: "- likes tea" })));
  expect(await screen.findByText(/stored as told/)).toBeInTheDocument();
});

test("coming later rows are disabled", async () => {
  const dlg = await openSettings("notifications");
  const row = within(dlg).getByText("Email through Aretlyx").closest(".sr") as HTMLElement;
  expect(row).toHaveAttribute("aria-disabled", "true");
  expect(within(row).getByText("Coming later")).toBeInTheDocument();
  expect(within(row).queryByRole("switch")).toBeNull();
});

test("appearance theme applies immediately and persists", async () => {
  const dlg = await openSettings("appearance");
  fireEvent.click(within(dlg).getByRole("button", { name: /Tide/ }));
  expect(document.documentElement.classList.contains("t-tide")).toBe(true);
  expect(JSON.parse(localStorage.getItem("alpha-code-appearance") ?? "{}").theme).toBe("tide");
});

test("every SETTINGS key appears on its tab", async () => {
  const dlg = await openSettings();
  for (const def of SETTINGS) {
    act(() => useUi.getState().set({ settingsTab: def.tab }));
    expect(within(dlg).getAllByText(def.label).length).toBeGreaterThan(0);
  }
});

test("the mock has a default for every backend setting", () => {
  const d = settingsDefaults();
  for (const def of SETTINGS) if (!def.local && !def.later && !def.locked) expect(d).toHaveProperty([def.key]);
});

test("Esc closes settings", async () => {
  await openSettings();
  fireEvent.keyDown(window, { key: "Escape" });
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "Settings" })).toBeNull());
});

test("add MCP server sends the command and shows the new server", async () => {
  const dlg = await openSettings("customize");
  const add = spyOnCall("connectors.add");
  fireEvent.click(within(dlg).getByRole("button", { name: "Add MCP server" }));
  fireEvent.change(within(dlg).getByLabelText("Server name"), { target: { value: "Files" } });
  fireEvent.change(within(dlg).getByLabelText("Command"), { target: { value: "npx -y @modelcontextprotocol/server-filesystem C:/x" } });
  fireEvent.click(within(dlg).getByRole("button", { name: "Add server" }));
  await waitFor(() => expect(add).toHaveBeenCalledWith({ name: "Files", command: "npx", args: ["-y", "@modelcontextprotocol/server-filesystem", "C:/x"] }));
  expect(await within(dlg).findByText("Files")).toBeInTheDocument();
});

test("new skill sends its instructions and lists it", async () => {
  const dlg = await openSettings("customize");
  const make = spyOnCall("skills.create");
  fireEvent.click(within(dlg).getByRole("button", { name: "New skill" }));
  fireEvent.change(within(dlg).getByLabelText("Skill name"), { target: { value: "lf-only" } });
  fireEvent.change(within(dlg).getByLabelText("What it is for"), { target: { value: "Line endings" } });
  fireEvent.change(within(dlg).getByLabelText("Instructions"), { target: { value: "Write files with LF." } });
  fireEvent.click(within(dlg).getByRole("button", { name: "Save skill" }));
  await waitFor(() => expect(make).toHaveBeenCalledWith({ name: "lf-only", description: "Line endings", instructions: "Write files with LF." }));
  expect(await within(dlg).findByText("lf-only")).toBeInTheDocument();
});

test("browse plugins installs a bundle", async () => {
  const dlg = await openSettings("customize");
  const inst = spyOnCall("plugins.install");
  fireEvent.click(await within(dlg).findByRole("button", { name: "Install Test first" }));
  await waitFor(() => expect(inst).toHaveBeenCalledWith({ id: "test-first" }));
  expect(await within(dlg).findByRole("button", { name: "Remove Test first" })).toBeInTheDocument();
});

test("a marketplace is browsed and a plugin installs from its source", async () => {
  const dlg = await openSettings("customize");
  const inst = spyOnCall("plugins.install");
  fireEvent.click(await within(dlg).findByRole("button", { name: /obra\/superpowers-marketplace/ }));
  fireEvent.click(await within(dlg).findByRole("button", { name: "Install code-review from obra/superpowers-marketplace" }));
  await waitFor(() => expect(inst).toHaveBeenCalledWith({ source: "obra/superpowers-marketplace/plugins/code-review" }));
});

test("a remote MCP server is added by URL with its token as a bearer header", async () => {
  const dlg = await openSettings("customize");
  const add = spyOnCall("connectors.add");
  fireEvent.click(within(dlg).getByRole("button", { name: "Add MCP server" }));
  fireEvent.click(within(dlg).getByRole("button", { name: "Remote URL" }));
  fireEvent.change(within(dlg).getByLabelText("Server name"), { target: { value: "Docs" } });
  fireEvent.change(within(dlg).getByLabelText("URL"), { target: { value: "https://mcp.example.com/mcp" } });
  fireEvent.change(within(dlg).getByLabelText("Token"), { target: { value: "abc" } });
  fireEvent.click(within(dlg).getByRole("button", { name: "Add server" }));
  await waitFor(() => expect(add).toHaveBeenCalledWith({ name: "Docs", url: "https://mcp.example.com/mcp", headers: { Authorization: "Bearer abc" } }));
});
