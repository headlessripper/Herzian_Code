// Parity with the 21 approved boards (design/boards/*.dc.html): each board's route and state renders,
// and the three strings that most set that board apart are on screen.
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import type { MemNode } from "@/contract/types";
import type { Entry } from "@/native/fs";
import { useAppearance } from "@/store/settings";
import { useUi, type BubblePanel, type PaneId, type SettingsTab } from "@/store/ui";
import { renderApp } from "@/test/harness";
import type { ThemeName as Theme } from "@/lib/theme";

const fg = vi.hoisted(() => ({ acc: {} as Record<string, unknown>, nodes: [] as MemNode[] }));
vi.mock("3d-force-graph", () => ({
  default: class {
    constructor() { return new Proxy(this, { get: (t, k: string, me) => (k in t ? (t as never)[k] : (...a: unknown[]) => {
      if (k === "graphData") { if (a.length) { fg.nodes = (a[0] as { nodes: MemNode[] }).nodes; return me; } return { nodes: fg.nodes, links: [] }; }
      if (a.length) { fg.acc[k] = a[0]; return me; }
      return fg.acc[k];
    }) }); }
  },
}));
const W = "C:/Users/nateg/.alpha-code/worktrees/csvio/20261110-0412";
const e = (rel: string, dir = false): Entry => ({ path: `${W}/${rel}`, name: rel.split("/").pop()!, dir, size: 10 });
vi.mock("@/native/fs", async orig => ({
  ...(await orig<typeof import("@/native/fs")>()),
  fsTree: vi.fn(async () => [e("csvio", true), e("csvio/tokenizer.py"), e("csvio/reader.py"), e("tests", true), e("pyproject.toml"), e("README.md")]),
  fsRead: vi.fn(async () => ({ text: "def feed(self, chunk: str):\n", size: 28, binary: false, tooLarge: false })),
  fsReveal: vi.fn(async () => {}),
}));
vi.mock("@/native/browser", () => ({
  browserAvailable: () => true, browserOpen: vi.fn(async () => {}), browserNavigate: vi.fn(async () => {}), browserBounds: vi.fn(async () => {}),
  browserHide: vi.fn(async () => {}), browserClose: vi.fn(async () => {}), browserHistory: vi.fn(async () => {}),
  onBrowserBlocked: () => () => {}, onBrowserUrl: () => () => {},
}));
vi.mock("@/native/shot", () => ({
  shotTargets: vi.fn(async () => [{ kind: "screen", id: 1, title: "Main (main)" }]),
  shotCapture: vi.fn(async () => "/cache/shots/1.png"), shotSave: vi.fn(async () => "/cache/shots/1-marked.png"), shotSrc: (p: string) => `asset://${p}`,
}));
vi.mock("@/native/hw", async orig => ({
  ...(await orig<typeof import("@/native/hw")>()),
  bridgeHardware: vi.fn(async () => ({
    host: "Legion", cpu: { name: "i7-13650HX", cores: 14, threads: 20 }, ramMb: 32768,
    gpus: [{ name: "NVIDIA GeForce RTX 4060 Laptop GPU", vramMb: 8188, usedMb: 6348, topProcess: "llama-server" }],
    disks: [{ mount: "C:\\", freeMb: 421888 }],
  })),
}));
vi.mock("@/native/folders", () => {
  const list = [{ path: "C:\code\Alpha_Project", access: "run", pinned: true }, { path: "C:\code\Reclip", access: "edit", pinned: false }, { path: "C:\code\csvio", access: "edit", pinned: false }];
  return { foldersList: vi.fn(async () => list), foldersAdd: vi.fn(async () => list), foldersSetAccess: vi.fn(async () => list), foldersRemove: vi.fn(async () => list), foldersPin: vi.fn(async () => list) };
});
vi.mock("@/native/awake", () => ({ keepAwake: vi.fn(async () => true), onAwakeReleased: () => () => {} }));

class RO { observe() {} disconnect() {} unobserve() {} }
beforeEach(() => { vi.stubGlobal("ResizeObserver", RO); fg.acc = {}; fg.nodes = []; });

// What a person reads: the text, plus the placeholders of empty fields.
/** Canvases load lazily; under a full parallel run that can take a few seconds. */
const SLOW = 5000;
const text = () => [document.body.textContent ?? "", ...[...document.querySelectorAll<HTMLInputElement>("input[placeholder],textarea[placeholder]")].map(i => i.placeholder)]
  .join(" ").replace(/\s+/g, " ");
async function expectStrings(...want: string[]) {
  await waitFor(() => { for (const w of want) expect(text()).toContain(w); }, { timeout: SLOW });
}

interface Board { theme?: Theme; stage?: "mid" | "done"; route?: "new" | "session" | "agents" | "memory" | "tools"; pane?: PaneId;
  overlay?: "screenshot" | "cortex"; settings?: SettingsTab; panel?: BubblePanel; then?: () => Promise<void> }

async function show(b: Board) {
  if (b.theme) act(() => useAppearance.getState().update({ theme: b.theme! }));
  renderApp(b.stage ? { stage: b.stage } : undefined);
  await screen.findAllByText("CSV importer: quoted newlines");
  const route = b.route ?? "session";
  act(() => useUi.getState().go(route === "new" ? { view: "new" } : route === "session" ? { view: "session", id: "csv" } : { view: route, sessionId: "csv" }));
  if (route === "session") await waitFor(() => expect(document.querySelector(".mission")).not.toBeNull());
  if (b.pane) fireEvent.click(within(screen.getByRole("navigation", { name: "Panes" })).getByRole("button", { name: paneLabel(b.pane) }));
  if (b.overlay) act(() => useUi.getState().set({ overlay: b.overlay! }));
  if (b.settings) act(() => useUi.getState().set({ settingsTab: b.settings! }));
  if (b.panel) act(() => useUi.getState().set({ panel: b.panel! }));
  await b.then?.();
}
const paneLabel = (p: PaneId) => ({ terminal: "Terminal", changes: "Changes", browser: "Browser", files: "Files", tasks: "Tasks", sidechat: "Side chat" })[p];

const BOARDS: [string, Board, [string, string, string]][] = [
  ["Main", {}, ["Make the CSV importer accept quoted newlines without breaking the public API", "fix the tokenizer's quote state", "2 specialists out"]],
  ["MainPaper", { theme: "paper" }, ["Quoted fields with newlines in them split into two rows. Fix it, and don't change the public API.", "Ask first", "plan 4/7"]],
  ["Empty", { route: "new" }, ["What should I work on?", "Projects on this PC", "remembered for this project"]],
  ["EmptyTide", { route: "new", theme: "tide" }, ["Done when: tests pass", "from GitHub, into a folder here", "Themes"]],
  ["Agents", { route: "agents" }, ["The team", "Resting ground", "Holds the mission. Sent out two questions and reads what comes back."]],
  ["Memory", { route: "memory", then: async () => {
    await waitFor(() => expect(fg.nodes.length).toBeGreaterThan(0), { timeout: SLOW });
    act(() => (fg.acc.onNodeClick as (n: MemNode) => void)(fg.nodes.find(n => n.id === "m-lf")!));
  } }, ["Why Alpha believes this", "Changed over time", "Every node keeps where it came from."]],
  ["Tools", { route: "tools" }, ["Forged by Alpha", "Plugins and connectors", "Hostile CSV: quoted newlines, BOMs, mixed endings"]],
  ["Changes", { stage: "done", pane: "changes" }, ["Put on the ground", "run tests/io first: 9 s, and it catches tokenizer breaks", "Open PR"]],
  ["Browser", { pane: "browser" }, ["Alpha is reading", "Every site opens here.", "sign-ins stay yours."]],
  ["Files", { pane: "files", then: async () => { fireEvent.click(await screen.findByRole("button", { name: /^csvio\/tokenizer\.py/ })); } },
    ["Find a file", "csvio/tokenizer.py", "edited by Alpha"]],
  ["Tasks", { pane: "tasks" }, ["Sleep: consolidate today", "Proof run, 10 trials", "1 waiting on you"]],
  ["SideChat", { pane: "sidechat" }, ["Doesn't change the mission or touch files", "Add to mission as a constraint", "same mind, separate"]],
  ["Screenshot", { overlay: "screenshot" }, ["Send to Alpha", "Full screen", "Only the area you choose is sent, and it stays in this session."]],
  ["Cortex", { overlay: "cortex" }, ["The mind, its memory and the mission stay. Only the model it thinks with changes, from the next step.", "best record on planning in this project", "This session only"]],
  ["Bubble", { panel: "pc" }, ["Legion · 2 projects", "prune 1 stale", "Open a folder"]],
  ["SettingsCode", { settings: "code" }, ["How Alpha works in your projects.", "Route specialists by track record", "Default permission mode"]],
  ["SettingsNotifications", { settings: "notifications" }, ["When and how Alpha gets your attention.", "Alpha needs me", "Morning summary"]],
  ["SettingsCapabilities", { settings: "capabilities" }, ["What Alpha may do on this PC. Learning can narrow these, never widen them.", "Bridge: keep this PC awake", "Change system settings"]],
  ["SettingsAlpha", { settings: "alpha" }, ["One mind across every session and every cortex.", "Forget everything about me", "Remember across sessions"]],
  ["SettingsCustomize", { settings: "customize" }, ["Connectors, skills and plugins. Alpha can also forge its own.", "Add MCP server", "New skill"]],
  ["SettingsAppearance", { settings: "appearance" }, ["Herzian Code shares Aretlyx's layout and wears its own colours.", "Match Windows", "Where Terminal, Changes and the rest sit"]],
];

test("there is one case per approved board", () => {
  expect(BOARDS).toHaveLength(21);
});

describe.each(BOARDS)("board %s", (_name, board, strings) => {
  it("renders its three distinctive strings", async () => {
    await show(board);
    await expectStrings(...strings);
    if (board.theme) expect(document.documentElement.classList.contains(`t-${board.theme}`)).toBe(true);
  });
});
