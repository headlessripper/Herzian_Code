import { describe, expect, it } from "vitest";
import type { BgTask, SessionSummary } from "@/contract/types";
import { taskSummary } from "./tasks";

const s = (id: string, status: string) => ({ id, title: id, status, archived: false, elapsed: "1m" }) as unknown as SessionSummary;
const t = (id: string, kind: BgTask["kind"], status: BgTask["status"]) =>
  ({ id, kind, status, title: id, detail: "", tail: [], sessionId: "a", keepAwake: false }) as unknown as BgTask;

describe("task summary (the dock pane and the bubble count the same work)", () => {
  it("counts running sessions and running background work together", () => {
    const r = taskSummary([s("a", "running"), s("b", "waiting"), s("c", "idle")],
      { x: t("x", "server", "running"), y: t("y", "session", "running"), z: t("z", "scheduled", "scheduled") });
    expect(r.runningCount).toBe(2);
    expect(r.running.map(x => x.id)).toEqual(["a"]);
    expect(r.waiting.map(x => x.id)).toEqual(["b"]);
    expect(r.background.map(x => x.id)).toEqual(["x"]);
    expect(r.scheduled.map(x => x.id)).toEqual(["z"]);
  });
});
