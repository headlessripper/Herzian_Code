// @vitest-environment node
import type { RpcClient } from "@/rpc/client";
import { answerAsk, resetAnswers } from "@/session/answer";
import { shouldNotify } from "./notify";

const on = { "notify.os": true, "notify.needsMe": true, "notify.jobDone": true };
const ask = { type: "notify" as const, sessionId: "httpx", title: "Alpha needs you", body: "push?", askId: "a1" };
const done = { type: "notify" as const, sessionId: "csv", title: "Alpha finished", body: "3 checks pass" };

test("notification only when unfocused and setting on", () => {
  expect(shouldNotify(ask, { focused: false, settings: on })).toBe(true);
  expect(shouldNotify(ask, { focused: true, settings: on })).toBe(false);
  expect(shouldNotify(ask, { focused: false, settings: { ...on, "notify.needsMe": false } })).toBe(false);
  expect(shouldNotify(done, { focused: false, settings: { ...on, "notify.needsMe": false } })).toBe(true);
  expect(shouldNotify(done, { focused: false, settings: { ...on, "notify.jobDone": false } })).toBe(false);
  expect(shouldNotify(done, { focused: false, settings: { ...on, "notify.os": false } })).toBe(false);
  expect(shouldNotify({ ...ask, screenshot: true }, { focused: false, settings: on })).toBe(true);
});

test("notification answer plus in-app answer sends once", async () => {
  resetAnswers();
  let calls = 0;
  const c = { call: async () => { calls++; await new Promise(r => setTimeout(r, 5)); return {}; } } as unknown as RpcClient;
  await Promise.all([answerAsk(c, "httpx", "a1", "once"), answerAsk(c, "httpx", "a1", "once")]);
  expect(calls).toBe(1);
});
