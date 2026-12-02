import { create } from "zustand";
import type { Profile } from "@/contract/types";
import type { RpcClient } from "@/rpc/client";

const PROFILE_TRIES = 60;
const PROFILE_RETRY_MS = 1000;

/** The person's profile (Settings > Your Alpha > You, the first-run welcome, the rail's avatar). */
export const useProfile = create<{ p: Profile | null; loaded: boolean; load: (c: RpcClient) => Promise<void>; put: (p: Profile) => void }>(set => ({
  p: null,
  loaded: false,
  load: async c => {
    // The backend may still be starting (or not listening yet): keep asking, so the welcome and the avatar appear.
    for (let i = 0; i < PROFILE_TRIES; i++) {
      try { set({ p: await c.call("profile.get", {}), loaded: true }); return; } catch { /* try again */ }
      await new Promise(r => setTimeout(r, PROFILE_RETRY_MS));
    }
    set({ loaded: true });
  },
  put: p => set({ p, loaded: true }),
}));
