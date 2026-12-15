import { BOOT_POLL_MS, RpcClient, RpcError, type Transport } from "./client";

class FakeTransport implements Transport {
  sent: string[] = [];
  private msg: ((t: string) => void)[] = [];
  private st: ((s: "open" | "closed") => void)[] = [];
  send(text: string) { this.sent.push(text); }
  onMessage(cb: (t: string) => void) { this.msg.push(cb); }
  onState(cb: (s: "open" | "closed") => void) { this.st.push(cb); }
  close() {}
  push(text: string) { for (const cb of this.msg) cb(text); }
  setState(s: "open" | "closed") { for (const cb of this.st) cb(s); }
  last() { return JSON.parse(this.sent[this.sent.length - 1]); }
}

afterEach(() => vi.useRealTimers());

test("call resolves by id", async () => {
  const t = new FakeTransport(); const c = new RpcClient(t);
  const p = c.call("session.get", { id: "s1" });
  const req = JSON.parse(t.sent[0]);
  expect(req).toMatchObject({ jsonrpc: "2.0", method: "session.get", params: { id: "s1" } });
  t.push(JSON.stringify({ jsonrpc: "2.0", id: req.id, result: { ok: 1 } }));
  await expect(p).resolves.toEqual({ ok: 1 });
});

test("error frame rejects with code", async () => {
  const t = new FakeTransport(); const c = new RpcClient(t);
  const p = c.call("cortex.list", {});
  t.push(JSON.stringify({ jsonrpc: "2.0", id: t.last().id, error: { code: -32601, message: "no such method" } }));
  await expect(p).rejects.toMatchObject({ code: -32601, message: "no such method" });
  await expect(p).rejects.toBeInstanceOf(RpcError);
});

test("timeout rejects", async () => {
  vi.useFakeTimers();
  const t = new FakeTransport(); const c = new RpcClient(t, 15000);
  const p = c.call("cortex.list", {});
  const done = expect(p).rejects.toMatchObject({ code: "timeout" });
  vi.advanceTimersByTime(15000);
  await done;
});

test("disconnect rejects pending and reports closed", async () => {
  const t = new FakeTransport(); const c = new RpcClient(t);
  const states: string[] = []; c.onState(s => states.push(s));
  t.setState("open");
  const p = c.call("session.list", {});
  t.setState("closed");
  await expect(p).rejects.toMatchObject({ code: "disconnected" });
  expect(c.state).toBe("closed");
  expect(states).toEqual(["open", "closed"]);
});

test("call while closed rejects at once", async () => {
  const t = new FakeTransport(); const c = new RpcClient(t);
  t.setState("closed");
  await expect(c.call("session.list", {})).rejects.toMatchObject({ code: "disconnected" });
});

test("events reach subscribers and unsubscribe works", () => {
  const t = new FakeTransport(); const c = new RpcClient(t);
  const cb = vi.fn(); const off = c.onEvent(cb);
  const ev = { jsonrpc: "2.0", method: "event", params: { type: "changes", sessionId: "csv" } };
  t.push(JSON.stringify(ev));
  expect(cb).toHaveBeenCalledWith({ type: "changes", sessionId: "csv" });
  off(); t.push(JSON.stringify(ev));
  expect(cb).toHaveBeenCalledTimes(1);
});

test("reconnect re-sends events.subscribe", async () => {
  const t = new FakeTransport(); const c = new RpcClient(t);
  t.setState("open");
  const p = c.call("events.subscribe", { sessionId: "csv" });
  t.push(JSON.stringify({ jsonrpc: "2.0", id: t.last().id, result: {} }));
  await p;
  t.setState("closed"); t.setState("open");
  expect(t.last()).toMatchObject({ method: "events.subscribe", params: { sessionId: "csv" } });
});

test("reconnect re-sends every subscription, not just the last", async () => {
  const t = new FakeTransport(); const c = new RpcClient(t);
  t.setState("open");
  for (const params of [{}, { sessionId: "csv" }]) {
    const p = c.call("events.subscribe", params);
    t.push(JSON.stringify({ jsonrpc: "2.0", id: t.last().id, result: {} }));
    await p;
  }
  const before = t.sent.length;
  t.setState("closed"); t.setState("open");
  const replayed = t.sent.slice(before).map(s => JSON.parse(s)).filter(m => m.method === "events.subscribe").map(m => m.params);
  expect(replayed).toEqual(expect.arrayContaining([{}, { sessionId: "csv" }]));
});

test("garbage frame is ignored", () => {
  const t = new FakeTransport(); new RpcClient(t);
  expect(() => t.push("not json")).not.toThrow();
  expect(() => t.push(JSON.stringify({ jsonrpc: "2.0", id: 999, result: 1 }))).not.toThrow();
});

test("a call answered 'booting' is sent again once Alpha is ready", async () => {
  vi.useFakeTimers();
  const t = new FakeTransport(); const c = new RpcClient(t, 60000);
  t.setState("open");
  const p = c.call("session.list", {});
  t.push(JSON.stringify({ jsonrpc: "2.0", id: t.last().id, error: { code: -32001, message: "Alpha is booting: loading" } }));
  await vi.advanceTimersByTimeAsync(BOOT_POLL_MS);
  const status = t.last();
  expect(status.method).toBe("app.status");
  t.push(JSON.stringify({ jsonrpc: "2.0", id: status.id, result: { ready: true, stage: "ready" } }));
  await vi.advanceTimersByTimeAsync(0);
  const again = t.last();
  expect(again.method).toBe("session.list");
  t.push(JSON.stringify({ jsonrpc: "2.0", id: again.id, result: { sessions: [], proposals: [] } }));
  await expect(p).resolves.toEqual({ sessions: [], proposals: [] });
});

test("a request that times out while queued is never sent later", async () => {
  vi.useFakeTimers();
  const queue: string[] = [];
  const t: Transport = {
    send(text) { queue.push(text); return () => { const i = queue.indexOf(text); if (i >= 0) queue.splice(i, 1); }; },
    onMessage() {}, onState() {}, close() {},
  };
  const c = new RpcClient(t, 1000);
  const p = c.call("session.list", {});
  const done = expect(p).rejects.toMatchObject({ code: "timeout" });
  expect(queue.length).toBe(1);
  vi.advanceTimersByTime(1000);
  await done;
  expect(queue.length).toBe(0);
});
