// "Keep this PC awake" (src-tauri/src/awake.rs). Holds off system sleep, never the screen.
import { invoke, isTauri } from "./tauri";

/** Returns whether the PC is now held awake. With `onBattery` false it lets go when the charger is pulled. */
export const keepAwake = (on: boolean, onBattery: boolean) => invoke<boolean>("bridge_keep_awake", { on, onBattery });

/** Rust let go because the PC went on battery. */
export function onAwakeReleased(cb: () => void): () => void {
  if (!isTauri()) return () => {};
  let un: (() => void) | undefined, gone = false;
  void import("@tauri-apps/api/event").then(({ listen }) => listen("awake://released", () => cb())).then(u => {
    if (gone) u(); else un = u;
  });
  return () => { gone = true; un?.(); };
}
