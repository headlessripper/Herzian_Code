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
  new WebviewWindow(label, { url, width: 720, height: 800, decorations: false, title: `Herzian Code · ${pane}` });
}

/** Opens a web page in its own native window (the browser pane, popped out). */
export async function openWebWindow(url: string, sessionId: string): Promise<void> {
  if (!url) return;
  if (!isTauri()) { window.open(url, "_blank", "noopener,noreferrer,width=1100,height=820"); return; }
  const { WebviewWindow } = await import("@tauri-apps/api/webviewWindow");
  const label = `pane-web-${sessionId}-${Date.now().toString(36)}`.replace(/[^a-zA-Z0-9\-/:_]/g, "_");
  new WebviewWindow(label, { url, width: 1100, height: 820, title: url, decorations: true });
}
