// The backend the desktop app starts for itself (src-tauri/src/sidecar.rs), and fetches on the first run
// (src-tauri/src/backend_get.rs): the app and its backend ship apart, so the backend can be updated on its own.
import { invoke, isTauri } from "./tauri";

export type SidecarStatus = { managed: boolean; running: boolean; port: number; pid?: number; log?: string; error?: string; missing?: boolean };

export type SetupEvent =
  | { event: "looking" }
  | { event: "started"; version: string; file: string; total: number }
  | { event: "progress"; received: number }
  | { event: "retrying"; received: number; attempt: number }
  | { event: "verifying" }
  | { event: "installing" }
  | { event: "done"; version: string };

export const sidecarAvailable = () => isTauri();
export const sidecarStatus = () => invoke<SidecarStatus>("sidecar_status");
/** Stop and start the backend the app runs (its settings are read when it loads). */
export const sidecarRestart = () => invoke<void>("sidecar_restart");

/** Download the newest backend from the project's GitHub releases, check it and name it the one to run. */
export async function backendInstall(onEvent: (e: SetupEvent) => void): Promise<string> {
  const { Channel } = await import("@tauri-apps/api/core");
  const ch = new Channel<SetupEvent>();
  ch.onmessage = onEvent;
  return invoke<string>("backend_install", { onEvent: ch });
}

/** Run an app installer the backend downloaded (Settings > Updates); the app quits so it can be replaced. */
export const runInstaller = (path: string) => invoke<void>("app_run_installer", { path });

/** This app's own version (the window, not the backend). */
export async function appVersion(): Promise<string> {
  if (!isTauri()) return "";
  const { getVersion } = await import("@tauri-apps/api/app");
  return getVersion();
}
