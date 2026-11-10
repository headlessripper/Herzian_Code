// Test helpers: the real App over the in-process mock backend.
import { act, render, screen, waitFor } from "@testing-library/react";
import type { MockInstance } from "vitest";
import App from "@/App";
import type { MethodName } from "@/contract/methods";
import { RpcClient } from "@/rpc/client";
import { resetStores } from "@/store/reset";
import { createMemoryTransport, createMockBackend, type MemoryTransport, type MockOptions } from "../../mock/backend";

export let transport: MemoryTransport;
export let client: RpcClient;
let callSpy: MockInstance | null = null;

export function makeClient(opts?: MockOptions) {
  resetStores();
  transport = createMemoryTransport(createMockBackend(opts));
  client = new RpcClient(transport);
  return client;
}

export function TestApp({ opts }: { opts?: MockOptions }) {
  return <App client={client ?? makeClient(opts)} />;
}

export function renderApp(opts?: MockOptions) {
  makeClient(opts);
  return render(<App client={client} />);
}

/** A spy called with the params of every RpcClient.call of one method (the call still goes through). Several may be live at once. */
const spies = new Map<MethodName, ReturnType<typeof vi.fn>>();
export function spyOnCall(method: MethodName) {
  const spy = vi.fn();
  spies.set(method, spy);
  if (!callSpy) {
    const original = client.call.bind(client);
    callSpy = vi.spyOn(client, "call").mockImplementation(((m: MethodName, p: never) => {
      spies.get(m)?.(p);
      return original(m, p);
    }) as never);
  }
  return spy;
}

export async function openSession(id: string, opts?: MockOptions) {
  renderApp(opts);
  const { useUi } = await import("@/store/ui");
  await screen.findAllByText("CSV importer: quoted newlines");
  act(() => useUi.getState().go({ view: "session", id }));
  await waitFor(() => expect(document.querySelector(".mission")).not.toBeNull());
}

afterEach(() => { callSpy?.mockRestore(); callSpy = null; spies.clear(); });
