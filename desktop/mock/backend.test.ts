import type { AppEvent } from "../src/contract/events";
import type { Session } from "../src/contract/types";
import { RpcClient } from "../src/rpc/client";
import { createMemoryTransport, createMockBackend } from "./backend";
import { buildMemoryGraph } from "./memory-graph";

test("session.list has the board's sessions and proposal", async () => {
  const b = createMockBackend();
  const r = (await b.handle("session.list", {})) as { sessions: { title: string; group: string; pinned: boolean }[]; proposals: { title: string }[] };
  const titles = r.sessions.map(s => s.title);
  expect(titles).toEqual(expect.arrayContaining([
    "CSV importer: quoted newlines", "Upgrade httpx to 0.28", "Flaky test in test_people",
    "Port the bridge to macOS", "Proof run: harder claims", "Memory soak, 90 days",
  ]));
  expect(r.proposals[0].title).toBe("Prune 6 stale worktrees");
  expect(r.sessions.find(s => s.title === "Flaky test in test_people")!.group).toBe("Today");
  expect(r.sessions.find(s => s.title === "Memory soak, 90 days")!.group).toBe("This week");
});

test("the csv session is the Main board mid-job", async () => {
  const s = (await createMockBackend().handle("session.get", { id: "csv" })) as Session;
  expect(s.mission.objective).toBe("Make the CSV importer accept quoted newlines without breaking the public API");
  expect(s.mission.step).toBe(41);
  expect(s.mission.criteria.map(c => c.last)).toEqual(["pass", "fail", "unknown"]);
  expect(s.turns.map(t => t.kind)).toEqual(["user", "alpha", "tool", "tool", "decision", "ask"]);
});

test("done stage is the Changes board", async () => {
  const s = (await createMockBackend({ stage: "done" }).handle("session.get", { id: "csv" })) as Session;
  expect(s.mission.step).toBe(57);
  expect(s.mission.criteria.every(c => c.last === "pass")).toBe(true);
  expect(s.turns.some(t => t.kind === "learned")).toBe(true);
});

test("answering the ask once records it and is idempotent", async () => {
  const b = createMockBackend(); const ev: AppEvent[] = []; b.onEvent(e => ev.push(e));
  const s = (await b.handle("session.get", { id: "csv" })) as Session;
  const ask = s.turns.find(t => t.kind === "ask")!;
  if (ask.kind !== "ask") throw new Error("no ask");
  await b.handle("permission.answer", { sessionId: "csv", askId: ask.askId, choice: "once" });
  await b.handle("permission.answer", { sessionId: "csv", askId: ask.askId, choice: "deny" });
  const again = (await b.handle("session.get", { id: "csv" })) as Session;
  const a2 = again.turns.find(t => t.kind === "ask");
  expect(a2 && a2.kind === "ask" && a2.answered).toBe("once");
  expect(ev.filter(e => e.type === "turn").length).toBe(1);
});

test("overrule writes a constraint", async () => {
  const b = createMockBackend();
  const s = (await b.handle("session.get", { id: "csv" })) as Session;
  const before = s.record.length;
  const dec = s.turns.find(t => t.kind === "decision")!;
  if (dec.kind !== "decision") throw new Error("no decision");
  const entry = (await b.handle("decision.overrule", { sessionId: "csv", entryId: dec.entry.id, constraint: "Return a list" })) as { kind: string; by: string; text: string };
  expect(entry).toMatchObject({ kind: "constraint", by: "Nate", text: "Return a list" });
  const after = (await b.handle("session.get", { id: "csv" })) as Session;
  expect(after.record.length).toBe(before + 1);
});

test("sessions are isolated per backend", async () => {
  const a = createMockBackend(); const b = createMockBackend();
  await a.handle("session.delete", { id: "flaky" });
  const r = (await b.handle("session.list", {})) as { sessions: { id: string }[] };
  expect(r.sessions.map(s => s.id)).toContain("flaky");
});

test("unknown method is -32601", async () => {
  await expect(createMockBackend().handle("nope", {})).rejects.toMatchObject({ code: -32601 });
});

test("bad params are -32602", async () => {
  await expect(createMockBackend().handle("session.get", { id: "no-such" })).rejects.toMatchObject({ code: -32602 });
});

test("memory graph is deterministic and sized", () => {
  const a = buildMemoryGraph(7, 320), b = buildMemoryGraph(7, 320);
  expect(a.nodes.length).toBe(320);
  expect(a).toEqual(b);
  expect(new Set(a.nodes.map(n => n.source))).toEqual(new Set(["lived", "told", "read", "inferred"]));
  expect(a.nodes.some(n => n.label === "LF line endings; check git diff --stat before committing")).toBe(true);
  const ids = new Set(a.nodes.map(n => n.id));
  expect(a.edges.every(e => ids.has(e.a) && ids.has(e.b))).toBe(true);
});

test("why trail for the LF node has the board's three steps", async () => {
  const b = createMockBackend();
  const g = buildMemoryGraph(7, 320);
  const lf = g.nodes.find(n => n.label.startsWith("LF line endings"))!;
  const why = (await b.handle("memory.why", { nodeId: lf.id })) as { text: string }[];
  expect(why.map(w => w.text)).toEqual(["Nate said so", "A commit rewrote 40 files as CRLF", "Reviewer confirmed it twice"]);
});

test("memory transport round-trips through RpcClient", async () => {
  const c = new RpcClient(createMemoryTransport(createMockBackend()));
  const list = await c.call("cortex.list", {});
  expect(list.map(x => x.label)).toContain("qwen2.5-coder:7b");
});

test("events reach a client over the memory transport", async () => {
  const b = createMockBackend();
  const c = new RpcClient(createMemoryTransport(b));
  const got: AppEvent[] = []; c.onEvent(e => got.push(e));
  await c.call("tasks.stop", { id: "watch" });
  expect(got.some(e => e.type === "task" && e.task.id === "watch" && e.task.status === "stopped")).toBe(true);
});

test("play emits a timed script and stop ends it", () => {
  vi.useFakeTimers();
  const b = createMockBackend({ speed: 1 });
  const got: AppEvent[] = []; b.onEvent(e => got.push(e));
  b.play();
  vi.advanceTimersByTime(2500 * 4);
  expect(got.length).toBeGreaterThanOrEqual(4);
  expect(got.some(e => e.type === "memory.recalled")).toBe(true);
  b.stop();
  const n = got.length;
  vi.advanceTimersByTime(25000);
  expect(got.length).toBe(n);
  vi.useRealTimers();
});
