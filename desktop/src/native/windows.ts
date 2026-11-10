import type { PaneId } from "@/store/ui";
import { isTauri } from "./tauri";

/** The URL a pane-only window loads: App renders just that pane. */
export const paneUrl = (pane: PaneId, sessionId: string) => `/?pane=${pane}&session=${encodeURIComponent(sessionId)}`;

/** Opens a pane in its own frameless 720x800 window (a browser tab outside the desktop app). */
export async function openPaneWindow(pane: PaneId, sessionId: string): Promise<void> {
  const url = paneUrl(pane, sessionId);
  if (!isTauri()) {
    window.open(url, "_blank", "width=720,height=800");
    return;
  }
  const { WebviewWindow } = await import("@tauri-apps/api/webviewWindow");
  const label = `pane-${pane}-${sessionId}`.replace(/[^a-zA-Z0-9\-/:_]/g, "_");
  const existing = await WebviewWindow.getByLabel(label);
  if (existing) { await existing.setFocus(); return; }
  new WebviewWindow(label, { url, width: 720, height: 800, decorations: false, title: `Alpha Code · ${pane}` });
}
