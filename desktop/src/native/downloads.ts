// Files Alpha asked for and Nate allowed, saved into Downloads (src-tauri/src/downloads.rs).
// Call downloadStart only after downloads.answer {allow: true}.
import { invoke, isTauri, DesktopOnly } from "./tauri";

export type DownloadEvent =
  | { event: "started"; total: number | null; path: string }
  | { event: "progress"; received: number }
  /** The connection dropped; the download picks up from `received` by itself. */
  | { event: "retrying"; received: number; attempt: number }
  | { event: "finished"; path: string; received: number };

/** Resolves with the saved path once the file is in Downloads. */
export async function downloadStart(id: string, url: string, name: string, onEvent: (e: DownloadEvent) => void): Promise<string> {
  if (!isTauri()) throw new DesktopOnly();
  const { Channel } = await import("@tauri-apps/api/core");
  const ch = new Channel<DownloadEvent>();
  ch.onmessage = onEvent;
  return invoke<string>("download_start", { id, url, name, onEvent: ch });
}
export const downloadCancel = (id: string) => invoke<void>("download_cancel", { id });
export const downloadReveal = (path: string) => invoke<void>("download_reveal", { path });
export const downloadOpen = (path: string) => invoke<void>("download_open", { path });
