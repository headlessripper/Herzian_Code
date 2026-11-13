import { useEffect } from "react";
import { create } from "zustand";
import type { AppEvent } from "@/contract/events";
import type { RpcClient } from "@/rpc/client";
import { env } from "./env";

/**
 * Auto refresh: one tick every page that loads data listens to. It moves on a timer, when the window comes back
 * into view, when the backend reconnects, and when an event says something app-wide changed. A page that reloads
 * on `tick` never shows stale data for longer than AUTO_REFRESH_MS.
 */
export const useRefresh = create<{ tick: number; bump(): void }>(set => ({
  tick: 0,
  bump: () => set(s => ({ tick: s.tick + 1 })),
}));

const CHANGES: AppEvent["type"][] = ["settings.changed", "connectors.changed", "models.status", "app.ready", "session.summary"];

/** Starts the ticker; AppFrame calls it once. */
export function useAutoRefresh(c: RpcClient) {
  useEffect(() => {
    const bump = () => useRefresh.getState().bump();
    let last = 0;
    const soon = () => { const now = Date.now(); if (now - last > 400) { last = now; bump(); } };   // collapse bursts
    const t = env.AUTO_REFRESH_MS > 0 ? setInterval(() => { if (document.visibilityState !== "hidden") bump(); }, env.AUTO_REFRESH_MS) : null;
    const seen = () => { if (document.visibilityState === "visible") soon(); };
    window.addEventListener("focus", soon);
    document.addEventListener("visibilitychange", seen);
    const offState = c.onState(s => { if (s === "open") soon(); });
    const offEvents = c.onEvent(e => { if (CHANGES.includes(e.type) && e.type !== "session.summary") soon(); });
    return () => {
      if (t) clearInterval(t);
      window.removeEventListener("focus", soon);
      document.removeEventListener("visibilitychange", seen);
      offState(); offEvents();
    };
  }, [c]);
}

/** The current tick, for a useEffect's deps. */
export const useTick = () => useRefresh(s => s.tick);
