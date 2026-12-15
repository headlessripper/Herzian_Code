import type { AppEvent } from "@/contract/events";
import type { MethodName, Params, Result } from "@/contract/methods";
import { env } from "@/lib/env";

export type ConnState = "open" | "closed";

export interface Transport {
  /** Sends now, or queues until the socket opens; the returned function takes a queued message back. */
  send(text: string): (() => void) | void;
  onMessage(cb: (text: string) => void): void;
  onState(cb: (s: ConnState) => void): void;
  close(): void;
}

export class RpcError extends Error {
  constructor(public code: number | "disconnected" | "timeout", message: string) {
    super(message);
    this.name = "RpcError";
  }
}

/** The sidecar's answer while Alpha is still loading (herzian/server/app.py BOOTING). */
export const BOOTING = -32001;
export const BOOT_POLL_MS = env.BOOT_POLL_MS;

type Pending = { resolve: (v: unknown) => void; reject: (e: RpcError) => void; timer: ReturnType<typeof setTimeout>; cancel?: () => void };

/** JSON-RPC 2.0 over one transport. Reconnecting is the transport's job; the client fails
 *  pending calls when the socket drops and re-subscribes to events when it comes back. */
export class RpcClient {
  state: ConnState = "open";
  private nextId = 1;
  private pending = new Map<number, Pending>();
  private events = new Set<(e: AppEvent) => void>();
  private states = new Set<(s: ConnState) => void>();
  /** Every subscription made, so a reconnect can make them all again (subscriptions add up; see methods.ts). */
  private subscriptions = new Map<string, Params<"events.subscribe">>();

  constructor(private t: Transport, private timeoutMs = env.RPC_TIMEOUT_MS) {
    t.onMessage(text => this.receive(text));
    t.onState(s => this.setState(s));
  }

  /** One request. A call made while Alpha boots waits for it to be ready and is sent again. */
  async call<M extends MethodName>(method: M, params: Params<M>): Promise<Result<M>> {
    const deadline = Date.now() + env.BOOT_WAIT_MS;
    for (;;) {
      try {
        return await this.once(method, params);
      } catch (e) {
        if (!(e instanceof RpcError) || e.code !== BOOTING || Date.now() > deadline) throw e;
        await this.untilReady();
      }
    }
  }

  private booting: Promise<void> | null = null;

  /** Resolves once the sidecar says Alpha is ready (or is a sidecar without app.status); rejects after BOOT_WAIT_MS. */
  untilReady(): Promise<void> {
    if (!this.booting) {
      const deadline = Date.now() + env.BOOT_WAIT_MS;
      this.booting = new Promise<void>((resolve, reject) => {
        const ask = () => {
          if (Date.now() > deadline) { reject(new RpcError("timeout", "Herzian Code did not finish booting")); return; }
          setTimeout(() => {
            this.once("app.status", {}).then(s => (s.ready ? resolve() : ask()), e => {
              if (e instanceof RpcError && e.code === -32601) resolve(); else ask();
            });
          }, BOOT_POLL_MS);
        };
        ask();
      }).finally(() => { this.booting = null; });
    }
    return this.booting;
  }

  private once<M extends MethodName>(method: M, params: Params<M>): Promise<Result<M>> {
    if (this.state === "closed") return Promise.reject(new RpcError("disconnected", "Herzian Code isn't running"));
    if (method === "events.subscribe") this.subscriptions.set(JSON.stringify(params), params as Params<"events.subscribe">);
    const id = this.nextId++;
    return new Promise<Result<M>>((resolve, reject) => {
      const timer = setTimeout(() => {
        this.pending.get(id)?.cancel?.();
        this.pending.delete(id);
        reject(new RpcError("timeout", `${method} timed out`));
      }, this.timeoutMs);
      const entry: Pending = { resolve: resolve as (v: unknown) => void, reject, timer };
      this.pending.set(id, entry);
      entry.cancel = this.t.send(JSON.stringify({ jsonrpc: "2.0", id, method, params })) || undefined;
    });
  }

  onEvent(cb: (e: AppEvent) => void): () => void {
    this.events.add(cb);
    return () => { this.events.delete(cb); };
  }

  onState(cb: (s: ConnState) => void): () => void {
    this.states.add(cb);
    return () => { this.states.delete(cb); };
  }

  close() { this.t.close(); }

  private setState(s: ConnState) {
    this.state = s;
    if (s === "closed") {
      for (const [id, p] of this.pending) {
        clearTimeout(p.timer);
        p.cancel?.();
        p.reject(new RpcError("disconnected", "Herzian Code isn't running"));
        this.pending.delete(id);
      }
    } else {
      // Fire and forget: the answer is {} and a failure shows as the banner anyway.
      for (const p of [...this.subscriptions.values()]) this.call("events.subscribe", p).catch(() => {});
    }
    for (const cb of this.states) cb(s);
  }

  private receive(text: string) {
    let msg: { id?: number; result?: unknown; error?: { code: number; message: string }; method?: string; params?: unknown };
    try { msg = JSON.parse(text); } catch { return; }
    if (!msg || typeof msg !== "object") return;
    if (msg.method === "event") {
      for (const cb of this.events) cb(msg.params as AppEvent);
      return;
    }
    if (typeof msg.id !== "number") return;
    const p = this.pending.get(msg.id);
    if (!p) return;
    this.pending.delete(msg.id);
    clearTimeout(p.timer);
    if (msg.error) p.reject(new RpcError(msg.error.code, msg.error.message));
    else p.resolve(msg.result);
  }
}
