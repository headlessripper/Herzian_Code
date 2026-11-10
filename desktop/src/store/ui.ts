import { create } from "zustand";

export type Route =
  | { view: "session"; id: string }
  | { view: "new" }
  | { view: "agents" | "memory" | "tools"; sessionId: string };
export type PaneId = "terminal" | "changes" | "browser" | "files" | "tasks" | "sidechat";
export type SettingsTab = "code" | "notifications" | "capabilities" | "alpha" | "customize" | "appearance";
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
  overlay: "screenshot" | "cortex" | "help" | null;
  /** Alpha asked for a screenshot: which session, and in its words. */
  shotAsk: { sessionId: string; text: string } | null;
  panel: BubblePanel | null;
  attachments: string[];
  /** Open modal dialogs; the browser webview hides while any is up so it never covers one. */
  modals: number;
  collapsed: Record<Collapsible, boolean>;
  /** Whose memory the Memory canvas shows: everything, or what Alpha knows about Nate. */
  memoryScope: "all" | "me";
  go(r: Route): void;
  set(p: Partial<Omit<UiState, "go" | "set" | "toggle">>): void;
  /** Fold or unfold a side panel (flip when `value` is left out); remembered across launches. */
  toggle(which: Collapsible, value?: boolean): void;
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
  attachments: [] as string[],
  modals: 0,
  memoryScope: "all" as "all" | "me",
  collapsed: { sidebar: false, dock: false, inspector: false } as Record<Collapsible, boolean>,
};

function loadCollapsed(): Record<Collapsible, boolean> {
  try {
    const c = JSON.parse(localStorage.getItem(COLLAPSED) ?? "null") as Partial<Record<Collapsible, boolean>> | null;
    return { ...initialUi.collapsed, ...(c ?? {}) };
  } catch { return { ...initialUi.collapsed }; }
}

export const useUi = create<UiState>((set, get) => ({
  ...initialUi,
  collapsed: loadCollapsed(),
  go: r => set({ route: r, autoRouted: true }),
  set: p => set(p),
  toggle: (which, value) => {
    const collapsed = { ...get().collapsed, [which]: value ?? !get().collapsed[which] };
    set({ collapsed });
    try { localStorage.setItem(COLLAPSED, JSON.stringify(collapsed)); } catch { /* storage blocked: this launch only */ }
  },
}));

/** The session the current route is about, if any. */
export function routeSessionId(r: Route): string | null {
  return r.view === "session" ? r.id : r.view === "new" ? null : r.sessionId;
}
