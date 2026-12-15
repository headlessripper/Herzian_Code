import { create } from "zustand";
import type { AppEvent } from "@/contract/events";

/** What Alpha told you while you worked (the notify events), newest first, for the bell. */
export interface InboxItem { id: number; sessionId: string; title: string; body: string; askId?: string; at: number; read: boolean; kind?: string }

const KEEP = 50;
let next = 1;

export const useInbox = create<{
  items: InboxItem[];
  apply(e: AppEvent): void;
  readAll(): void;
  clear(): void;
}>((set, get) => ({
  items: [],
  apply: e => {
    if (e.type !== "notify") return;
    const it: InboxItem = { id: next++, sessionId: e.sessionId, title: e.title, body: e.body, askId: e.askId, at: Date.now(), read: false, kind: e.kind };
    set({ items: [it, ...get().items].slice(0, KEEP) });
  },
  readAll: () => set({ items: get().items.map(i => (i.read ? i : { ...i, read: true })) }),
  clear: () => set({ items: [] }),
}));
