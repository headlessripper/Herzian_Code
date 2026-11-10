// What the ring round the bubble says about the open sessions.
import type { Mission, SessionSummary } from "@/contract/types";

export type Ring =
  | { kind: "waiting"; count: number }
  | { kind: "error" }
  | { kind: "working"; progress: number }
  | { kind: "done" }
  | { kind: "idle" };

/** Priority: waiting > error > working > done > idle. Progress is the running session's plan.current / steps. */
export function ringState(sessions: SessionSummary[], missions: Record<string, Mission | undefined>): Ring {
  const live = sessions.filter(s => !s.archived);
  const waiting = live.filter(s => s.status === "waiting").length;
  if (waiting) return { kind: "waiting", count: waiting };
  if (live.some(s => s.status === "failed")) return { kind: "error" };
  const run = live.find(s => s.status === "running");
  if (run) {
    const plan = missions[run.id]?.plan;
    return { kind: "working", progress: plan && plan.steps.length ? Math.min(1, plan.current / plan.steps.length) : 0 };
  }
  if (live.some(s => s.status === "done" || s.status === "review")) return { kind: "done" };
  return { kind: "idle" };
}
