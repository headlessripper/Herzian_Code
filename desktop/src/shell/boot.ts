import { create } from "zustand";

/** Whether Alpha has finished booting once in this window. The app's views mount only after
 *  that, so what they load at start comes from a ready mind; a later reconnect keeps them. */
export const useBoot = create<{ booted: boolean; setBooted: () => void }>(set => ({
  booted: false,
  setBooted: () => set({ booted: true }),
}));
