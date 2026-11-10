import { create } from "zustand";
import type { AppEvent } from "@/contract/events";
import type { BgTask } from "@/contract/types";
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
    set({ byId: { ...get().byId, ...Object.fromEntries(list.map(t => [t.id, trim(t)])) } });
  },
  apply(e) {
    if (e.type === "task") set({ byId: { ...get().byId, [e.task.id]: trim(e.task) } });
  },
}));

/** The tasks of one session plus the ones that belong to no session (scheduled work). */
export function tasksFor(byId: Record<string, BgTask>, sessionId: string) {
  return Object.values(byId).filter(t => t.sessionId === sessionId || t.sessionId === "");
}
