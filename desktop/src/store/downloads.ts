import { create } from "zustand";

/** What this app itself is saving into Downloads, by download id. Kept outside the panel, so closing the panel
 * mid-download loses neither the progress nor Open, Show and any error. */
export type LocalDownload = { received: number; total: number | null; path?: string; error?: string; note?: string; startedAt?: number };

export const useLocalDownloads = create<{ byId: Record<string, LocalDownload>; patch(id: string, p: Partial<LocalDownload>): void }>((set, get) => ({
  byId: {},
  patch: (id, p) => set({ byId: { ...get().byId, [id]: { ...{ received: 0, total: null }, ...get().byId[id], ...p } } }),
}));
