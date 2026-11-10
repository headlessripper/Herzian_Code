import { create } from "zustand";

export type Route =
  | { view: "session"; id: string }
  | { view: "new" }
  | { view: "agents" | "memory" | "tools"; sessionId: string };
export type PaneId = "terminal" | "changes" | "browser" | "files" | "tasks" | "sidechat";
export type SettingsTab = "code" | "notifications" | "capabilities" | "alpha" | "customize" | "appearance";
export type BubblePanel = "pc" | "downloads" | "bridge" | "tasks";

export const PANES: PaneId[] = ["terminal", "changes", "browser", "files", "tasks", "sidechat"];

interface UiState {
  route: Route;
  autoRouted: boolean;
  dock: PaneId[];
  activePane: PaneId;
  split: PaneId | null;
  settingsTab: SettingsTab | null;
  overlay: "screenshot" | "cortex" | "help" | null;
  panel: BubblePanel | null;
  attachments: string[];
  /** Open modal dialogs; the browser webview hides while any is up so it never covers one. */
  modals: number;
  go(r: Route): void;
  set(p: Partial<Omit<UiState, "go" | "set">>): void;
}

export const initialUi = {
  route: { view: "new" } as Route,
  autoRouted: false,
  dock: PANES,
  activePane: "terminal" as PaneId,
  split: null,
  settingsTab: null,
  overlay: null,
  panel: null,
  attachments: [] as string[],
  modals: 0,
};

export const useUi = create<UiState>(set => ({
  ...initialUi,
  go: r => set({ route: r, autoRouted: true }),
  set: p => set(p),
}));

/** The session the current route is about, if any. */
export function routeSessionId(r: Route): string | null {
  return r.view === "session" ? r.id : r.view === "new" ? null : r.sessionId;
}
