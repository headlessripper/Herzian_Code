// The one door to Rust. In a plain browser (npm run dev) there is no Tauri: callers show "desktop app only".
type W = Window & { __TAURI_INTERNALS__?: unknown };

export function isTauri(): boolean {
  return typeof window !== "undefined" && Boolean((window as W).__TAURI_INTERNALS__);
}

export class DesktopOnly extends Error {
  constructor() { super("desktop app only"); this.name = "DesktopOnly"; }
}

export async function invoke<T>(cmd: string, args?: Record<string, unknown>): Promise<T> {
  if (!isTauri()) throw new DesktopOnly();
  const { invoke: tauriInvoke } = await import("@tauri-apps/api/core");
  return tauriInvoke<T>(cmd, args);
}

/** Pick one folder with the OS dialog; null when cancelled or outside the app. */
export async function pickFolder(): Promise<string | null> {
  if (!isTauri()) return null;
  const { open } = await import("@tauri-apps/plugin-dialog");
  const r = await open({ directory: true, multiple: false });
  return typeof r === "string" ? r : null;
}

/** Pick files with the OS dialog; [] when cancelled or outside the app. */
export async function pickFiles(): Promise<string[]> {
  if (!isTauri()) return [];
  const { open } = await import("@tauri-apps/plugin-dialog");
  const r = await open({ multiple: true });
  return r == null ? [] : Array.isArray(r) ? r : [r];
}

/** Open a web link in the person's browser (a new tab outside the app). */
export async function openUrl(url: string): Promise<void> {
  if (!isTauri()) { window.open(url, "_blank", "noopener,noreferrer"); return; }
  const { openUrl: open } = await import("@tauri-apps/plugin-opener");
  await open(url);
}

/** Files dropped on the window, as paths (Tauri hands the paths; a browser cannot). Returns the unlisten. */
export async function onFileDrop(cb: (e: { type: "over" | "drop" | "leave"; paths: string[] }) => void): Promise<() => void> {
  if (!isTauri()) return () => {};
  const { getCurrentWebview } = await import("@tauri-apps/api/webview");
  return getCurrentWebview().onDragDropEvent(ev => {
    const p = ev.payload;
    if (p.type === "over" || p.type === "enter") cb({ type: "over", paths: "paths" in p ? p.paths : [] });
    else if (p.type === "drop") cb({ type: "drop", paths: p.paths });
    else cb({ type: "leave", paths: [] });
  });
}
