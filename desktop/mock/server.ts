// `npm run mock`: the mock backend on a local WebSocket, speaking the same JSON-RPC 2.0
// the app will speak to `python -m Alpha_Code serve`. Each connection gets its own state.
import { WebSocketServer } from "ws";
import { createMockBackend } from "./backend";
import { mockEnv } from "./env";

const stage = process.argv.includes("--done") ? "done" : "mid";
const wss = new WebSocketServer({ host: "127.0.0.1", port: mockEnv.PORT });

wss.on("connection", ws => {
  const b = createMockBackend({ stage });
  const off = b.onEvent(e => ws.send(JSON.stringify({ jsonrpc: "2.0", method: "event", params: e })));
  b.play();
  ws.on("message", async raw => {
    let req: { id?: number; method?: string; params?: unknown };
    try { req = JSON.parse(String(raw)); } catch { return; }
    if (typeof req.method !== "string") return;
    try {
      const result = await b.handle(req.method, req.params);
      if (req.id !== undefined) ws.send(JSON.stringify({ jsonrpc: "2.0", id: req.id, result }));
    } catch (err) {
      const e = err as { code?: number; message?: string };
      if (req.id !== undefined) ws.send(JSON.stringify({ jsonrpc: "2.0", id: req.id, error: { code: e.code ?? -32603, message: e.message ?? "error" } }));
    }
  });
  ws.on("close", () => { off(); b.stop(); });
});

wss.on("listening", () => console.log(`mock backend on ws://127.0.0.1:${mockEnv.PORT} (${stage})`));
