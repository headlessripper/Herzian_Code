// The built-in browser: a child webview Rust places over the pane's rect.
import { invoke, isTauri } from "./tauri";

export interface Rect { x: number; y: number; w: number; h: number }

export const browserAvailable = () => isTauri();
export const browserOpen = (session: string, url: string, r: Rect, allowed: string[], shared: boolean) =>
  invoke<void>("browser_open", { session, url, x: r.x, y: r.y, w: r.w, h: r.h, allowed, shared });
export const browserNavigate = (session: string, url: string) => invoke<void>("browser_navigate", { session, url });
export const browserBounds = (session: string, r: Rect) => invoke<void>("browser_bounds", { session, x: r.x, y: r.y, w: r.w, h: r.h });
/** -1 back, 1 forward, 0 reload. */
export const browserHistory = (session: string, step: number) => invoke<void>("browser_history", { session, step });
export const browserHide = (session: string) => invoke<void>("browser_hide", { session });
export const browserClose = (session: string) => invoke<void>("browser_close", { session });

function on(event: string, cb: (url: string) => void): () => void {
  let off: (() => void) | null = null;
  let gone = false;
  void import("@tauri-apps/api/event").then(({ listen }) => listen<{ url: string }>(event, e => cb(e.payload.url))).then(u => {
    if (gone) u(); else off = u;
  });
  return () => { gone = true; off?.(); };
}

/** A navigation the allowed-sites list stopped. */
export const onBrowserBlocked = (session: string, cb: (url: string) => void) => on(`browser-blocked://${session}`, cb);
/** Each finished page load, for the address bar. */
export const onBrowserUrl = (session: string, cb: (url: string) => void) => on(`browser-url://${session}`, cb);
