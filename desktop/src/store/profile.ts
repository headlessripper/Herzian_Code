import { create } from "zustand";
import type { Profile } from "@/contract/types";
import type { RpcClient } from "@/rpc/client";

/** The person's profile (Settings > Your Alpha > You, the first-run welcome, the rail's avatar). */
export const useProfile = create<{ p: Profile | null; loaded: boolean; load: (c: RpcClient) => Promise<void>; put: (p: Profile) => void }>(set => ({
  p: null,
  loaded: false,
  load: async c => {
    try { set({ p: await c.call("profile.get", {}), loaded: true }); } catch { set({ loaded: true }); }
  },
  put: p => set({ p, loaded: true }),
}));
