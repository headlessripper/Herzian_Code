// Screenshots Nate gives Alpha (src-tauri/src/shot.rs). The main window hides while one is taken.
import { convertFileSrc } from "@tauri-apps/api/core";
import { DesktopOnly, invoke, isTauri } from "./tauri";

export interface Target { kind: "screen" | "window"; id: number; title: string }

export const shotTargets = () => invoke<Target[]>("shot_targets");
/** Saves a PNG under the app cache and returns its path. */
export const shotCapture = (kind: Target["kind"], id: number, rect?: [number, number, number, number]) =>
  invoke<string>("shot_capture", rect ? { kind, id, rect } : { kind, id, rect: null });
/** The marked-up picture as PNG bytes; returns where it was saved. */
export async function shotSave(png: Uint8Array): Promise<string> {
  if (!isTauri()) throw new DesktopOnly();
  const { invoke: raw } = await import("@tauri-apps/api/core");
  return raw<string>("shot_save", png);
}
/** A capture as a same-origin blob URL. Read through IPC rather than the asset protocol, because an asset:// picture
 *  taints a canvas, and then the cropped or marked region cannot be exported. */
export async function shotSrc(path: string): Promise<string> {
  if (!isTauri()) return convertFileSrc(path);
  const { invoke: raw } = await import("@tauri-apps/api/core");
  const bytes = await raw<ArrayBuffer>("shot_bytes", { path });
  return URL.createObjectURL(new Blob([bytes], { type: "image/png" }));
}
