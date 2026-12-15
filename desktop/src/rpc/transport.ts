import { env } from "@/lib/env";
import type { ConnState, Transport } from "./client";

/** A WebSocket that keeps reconnecting: 250 ms, doubling, capped at RECONNECT_MAX_MS. */
export function createWsTransport(url: string, maxMs = env.RECONNECT_MAX_MS): Transport {
  const msg: ((t: string) => void)[] = [];
  const st: ((s: ConnState) => void)[] = [];
  let ws: WebSocket | null = null;
  let delay = 250;
  let closed = false;
  let timer: ReturnType<typeof setTimeout> | null = null;
  const queue: string[] = [];

  const connect = () => {
    if (closed) return;
    ws = new WebSocket(url);
    ws.onopen = () => {
      delay = 250;
      for (const cb of st) cb("open");
      while (queue.length && ws?.readyState === WebSocket.OPEN) ws.send(queue.shift()!);
    };
    ws.onmessage = e => { for (const cb of msg) cb(String(e.data)); };
    ws.onclose = () => {
      queue.length = 0;
      for (const cb of st) cb("closed");
      if (closed) return;
      timer = setTimeout(connect, delay);
      delay = Math.min(delay * 2, maxMs);
    };
    ws.onerror = () => { /* onclose follows */ };
  };
  connect();

  return {
    send(text) {
      if (ws?.readyState === WebSocket.OPEN) { ws.send(text); return () => {}; }
      queue.push(text);
      // A request that timed out while waiting for the socket must never go out later (it could start a job
      // or change a setting the UI already reported as failed): the caller drops it from the queue.
      return () => { const i = queue.indexOf(text); if (i >= 0) queue.splice(i, 1); };
    },
    onMessage(cb) { msg.push(cb); },
    onState(cb) { st.push(cb); },
    close() { closed = true; if (timer) clearTimeout(timer); ws?.close(); },
  };
}
