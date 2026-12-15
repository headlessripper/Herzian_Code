import { create } from "zustand";
import { env } from "@/lib/env";
import { readPersisted, writePersisted } from "@/lib/persist";

export type Route =
  | { view: "session"; id: string }
  | { view: "new" }
  | { view: "agents" | "memory" | "tools" | "models"; sessionId: string };
export type PaneId = "terminal" | "changes" | "browser" | "files" | "tasks" | "sidechat";
export type SettingsTab = "profile" | "code" | "voice" | "notifications" | "capabilities" | "alpha" | "customize" | "developer" | "environment" | "updates" | "appearance";
export type BubblePanel = "pc" | "downloads" | "bridge" | "tasks";
/** The side panels Nate can fold away: the sessions list, the pane dock, a canvas inspector. */
export type Collapsible = "sidebar" | "dock" | "inspector";
const COLLAPSED = "alpha-code-collapsed";

export const PANES: PaneId[] = ["terminal", "changes", "browser", "files", "tasks", "sidechat"];

interface UiState {
  route: Route;
  autoRouted: boolean;
  dock: PaneId[];
  activePane: PaneId;
  split: PaneId | null;
  settingsTab: SettingsTab | null;
  overlay: "screenshot" | "camera" | "cortex" | "help" | "tools" | "voice" | null;
  /** Alpha asked for a screenshot: which session, and in its words. */
  shotAsk: { sessionId: string; text: string; pictureId?: string } | null;
  panel: BubblePanel | null;
  /** The bubble's fan is out: the browser webview (a native layer above the page) steps aside for it. */
  bubbleOpen: boolean;
  attachments: string[];
  /** Open modal dialogs; the browser webview hides while any is up so it never covers one. */
  modals: number;
  /** What is folded now: Nate's own choice where he made one, else what the window width calls for. */
  collapsed: Record<Collapsible, boolean>;
  /** Nate's choices, remembered across launches; dropped when the window crosses that panel's width. */
  pinned: Partial<Record<Collapsible, boolean>>;
  /** Too narrow for the panel, by its threshold. */
  narrow: Record<Collapsible, boolean>;
  /** Whose memory the Memory canvas shows: everything, or what Alpha knows about Nate. */
  memoryScope: "all" | "me";
  /** The dock fills the session's whole work area (the conversation hides until it is restored). */
  dockMax: boolean;
  go(r: Route): void;
  set(p: Partial<Omit<UiState, "go" | "set" | "toggle" | "fit">>): void;
  /** Fold or unfold a side panel (flip when `value` is left out); remembered across launches. */
  toggle(which: Collapsible, value?: boolean): void;
  /** The window is now `width` px wide: fold or unfold whatever Nate has not decided himself. */
  fit(width: number): void;
}

export const initialUi = {
  route: { view: "new" } as Route,
  autoRouted: false,
  dock: PANES,
  activePane: "terminal" as PaneId,
  split: null,
  settingsTab: null,
  overlay: null,
  shotAsk: null,
  panel: null,
  bubbleOpen: false,
  attachments: [] as string[],
  modals: 0,
  memoryScope: "all" as "all" | "me",
  dockMax: false,
  collapsed: { sidebar: false, dock: false, inspector: false } as Record<Collapsible, boolean>,
  pinned: {} as Partial<Record<Collapsible, boolean>>,
  narrow: { sidebar: false, dock: false, inspector: false } as Record<Collapsible, boolean>,
};

const PANELS: Collapsible[] = ["sidebar", "dock", "inspector"];
const BELOW: Record<Collapsible, number> = { sidebar: env.FOLD_SIDEBAR_BELOW, dock: env.FOLD_DOCK_BELOW, inspector: env.FOLD_INSPECTOR_BELOW };

function loadPinned(): Partial<Record<Collapsible, boolean>> {
  try {
    const c = JSON.parse(localStorage.getItem(COLLAPSED) ?? "null") as Partial<Record<Collapsible, boolean>> | null;
    return c && typeof c === "object" ? Object.fromEntries(PANELS.filter(p => typeof c[p] === "boolean").map(p => [p, c[p]])) : {};
  } catch { return {}; }
}
function savePinned(p: Partial<Record<Collapsible, boolean>>) {
  try { localStorage.setItem(COLLAPSED, JSON.stringify(p)); } catch { /* storage blocked: this launch only */ }
}
const resolve = (pinned: Partial<Record<Collapsible, boolean>>, narrow: Record<Collapsible, boolean>) =>
  Object.fromEntries(PANELS.map(p => [p, pinned[p] ?? narrow[p]])) as Record<Collapsible, boolean>;

/** What the window was showing when the app last closed: the page, the panes and the memory scope. */
type Kept = Pick<UiState, "route" | "dock" | "activePane" | "split" | "memoryScope">;
const KEPT: (keyof Kept)[] = ["route", "dock", "activePane", "split", "memoryScope"];
function kept(): Partial<Kept> {
  const k = readPersisted<Partial<Kept>>("ui", {});
  return k && typeof k === "object" && (!k.route || typeof k.route.view === "string") ? k : {};
}

export const useUi = create<UiState>((set, get) => ({
  ...initialUi,
  ...kept(),
  pinned: loadPinned(),
  collapsed: resolve(loadPinned(), initialUi.narrow),
  go: r => set({ route: r, autoRouted: true }),
  set: p => set(p),
  toggle: (which, value) => {
    const pinned = { ...get().pinned, [which]: value ?? !get().collapsed[which] };
    set({ pinned, collapsed: resolve(pinned, get().narrow) });
    savePinned(pinned);
  },
  fit: width => {
    const narrow = Object.fromEntries(PANELS.map(p => [p, width < BELOW[p]])) as Record<Collapsible, boolean>;
    const was = get().narrow;
    if (PANELS.every(p => narrow[p] === was[p])) return;
    // Crossing a panel's width hands it back to the window; Nate's other choices stay.
    const pinned = { ...get().pinned };
    for (const p of PANELS) if (narrow[p] !== was[p]) delete pinned[p];
    set({ narrow, pinned, collapsed: resolve(pinned, narrow) });
    savePinned(pinned);
  },
}));

/** The session the current route is about, if any. */
export function routeSessionId(r: Route): string | null {
  return r.view === "session" ? r.id : r.view === "new" ? null : r.sessionId;
}

// Saved as it changes, so the app opens where it was left.
useUi.subscribe((s, prev) => {
  if (KEPT.some(k => s[k] !== prev[k])) writePersisted("ui", Object.fromEntries(KEPT.map(k => [k, s[k]])));
});
