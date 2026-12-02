import { create } from "zustand";
import type { AppEvent } from "@/contract/events";
import type { Proposal, Session, SessionSummary } from "@/contract/types";
import type { RpcClient } from "@/rpc/client";

interface SessionsState {
  list: SessionSummary[];
  proposals: Proposal[];
  open: Record<string, Session>;
  recalled: Record<string, string[]>;
  loaded: boolean;
  load(c: RpcClient): Promise<void>;
  openSession(c: RpcClient, id: string): Promise<void>;
  apply(e: AppEvent): void;
}

export const initialSessions = { list: [], proposals: [], open: {}, recalled: {}, loaded: false };

export const useSessions = create<SessionsState>((set, get) => ({
  ...initialSessions,
  async load(c) {
    const r = await c.call("session.list", {});
    set({ list: r.sessions, proposals: r.proposals, loaded: true });
  },
  async openSession(c, id) {
    const s = await c.call("session.get", { id });
    set({ open: { ...get().open, [id]: s } });
    await c.call("events.subscribe", { sessionId: id }).catch(() => {});
  },
  apply(e) {
    const { open, list } = get();
    switch (e.type) {
      case "session.summary": {
        const s = e.summary;
        const rest = list.filter(x => x.id !== s.id);
        const i = list.findIndex(x => x.id === s.id);
        const next = s.archived ? rest : i >= 0 ? list.map(x => (x.id === s.id ? s : x)) : [s, ...list];
        const o = open[s.id];
        set({ list: next, open: o ? { ...open, [s.id]: { ...o, summary: s } } : open });
        return;
      }
      case "mission": {
        const o = open[e.sessionId];
        if (o) set({ open: { ...open, [e.sessionId]: { ...o, mission: e.mission } } });
        return;
      }
      case "route": {
        const o = open[e.sessionId];
        if (o) set({ open: { ...open, [e.sessionId]: { ...o, mission: { ...o.mission, route: e.route }, worked: o.worked || e.route.mode === "execute" } } });
        return;
      }
      case "context": {
        const o = open[e.sessionId];
        if (o) set({ open: { ...open, [e.sessionId]: { ...o, context: e.context } } });
        return;
      }
      case "turn": {
        const o = open[e.sessionId];
        if (!o) return;
        const i = o.turns.findIndex(t => t.id === e.turn.id);
        const turns = i >= 0 ? o.turns.map(t => (t.id === e.turn.id ? e.turn : t)) : [...o.turns, e.turn];
        set({ open: { ...open, [e.sessionId]: { ...o, turns } } });
        return;
      }
      case "record": {
        const o = open[e.sessionId];
        if (!o) return;
        const i = o.record.findIndex(r => r.id === e.entry.id);
        const record = i >= 0 ? o.record.map(r => (r.id === e.entry.id ? e.entry : r)) : [...o.record, e.entry];
        set({ open: { ...open, [e.sessionId]: { ...o, record } } });
        return;
      }
      case "memory.recalled":
        set({ recalled: { ...get().recalled, [e.sessionId]: e.nodeIds } });
        return;
      default:
    }
  },
}));
