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
