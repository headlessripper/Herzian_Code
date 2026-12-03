import { useEffect } from "react";
import { create } from "zustand";
import type { AppEvent } from "@/contract/events";
import type { BgTask, SessionSummary } from "@/contract/types";
import type { RpcClient } from "@/rpc/client";

/** Lines of a task's output the app keeps (and shows). */
export const TAIL_LINES = 200;

interface TasksState {
  byId: Record<string, BgTask>;
  load(c: RpcClient, sessionId?: string): Promise<void>;
  apply(e: AppEvent): void;
}

const trim = (t: BgTask): BgTask => (t.tail.length > TAIL_LINES ? { ...t, tail: t.tail.slice(-TAIL_LINES) } : t);

export const initialTasks = { byId: {} as Record<string, BgTask> };

export const useTasks = create<TasksState>((set, get) => ({
  ...initialTasks,
  async load(c, sessionId) {
    const list = await c.call("tasks.list", sessionId ? { sessionId } : {});
    // what the backend no longer lists is gone (in this scope), so finished work does not linger forever
    const keep = Object.fromEntries(Object.entries(get().byId).filter(([, t]) => sessionId ? t.sessionId !== sessionId : false));
    set({ byId: { ...keep, ...Object.fromEntries(list.map(t => [t.id, trim(t)])) } });
  },
  apply(e) {
    if (e.type === "task") set({ byId: { ...get().byId, [e.task.id]: trim(e.task) } });
  },
}));

/** The tasks of one session plus the ones that belong to no session (scheduled work). */
export function tasksFor(byId: Record<string, BgTask>, sessionId: string) {
  return Object.values(byId).filter(t => t.sessionId === sessionId || t.sessionId === "");
}

/** What runs on this PC, the same everywhere it is shown (the dock's Tasks pane and the bubble's Tasks panel):
 *  sessions working or waiting on Nate, background tasks, scheduled work, and how many run now. */
export function taskSummary(list: SessionSummary[], byId: Record<string, BgTask>) {
  const live = list.filter(s => !s.archived);
  const running = live.filter(s => s.status === "running");
  const waiting = live.filter(s => s.status === "waiting");
  const all = Object.values(byId);
  const background = all.filter(t => t.kind !== "session" && t.status !== "scheduled");
  const scheduled = all.filter(t => t.status === "scheduled");
  const runningCount = running.length + background.filter(t => t.status === "running").length;
  return { running, waiting, background, scheduled, runningCount };
}

/** Seconds between task refreshes while something runs (background output has no event of its own). */
const POLL_MS = 2500;

/** Keeps the task list live: loads now, again on tasks.changed / agents events, and every few seconds while work runs. */
export function useLiveTasks(c: RpcClient, sessionId?: string) {
  const load = useTasks(s => s.load);
  const busy = useTasks(s => Object.values(s.byId).some(t => (t.status === "running" || t.status === "waiting") && (!sessionId || t.sessionId === sessionId)));
  useEffect(() => {
    const go = () => void load(c, sessionId).catch(() => {});
    go();
    return c.onEvent(e => { if (e.type === "tasks.changed" || e.type === "agents" || e.type === "session.summary") go(); });
  }, [c, sessionId, load]);
  useEffect(() => {
    if (!busy) return;
    const t = setInterval(() => void load(c, sessionId).catch(() => {}), POLL_MS);
    return () => clearInterval(t);
  }, [busy, c, sessionId, load]);
}
