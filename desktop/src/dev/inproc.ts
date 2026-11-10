// Dev only (?mock=inproc): the mock backend inside the page, for a browser with no mock server running.
// The one app file allowed to import mock/ (see no-mock-imports.test.ts); main.tsx loads it only in DEV.
import { RpcClient } from "@/rpc/client";
import { createMemoryTransport, createMockBackend } from "../../mock/backend";

export function inprocClient(stage: "mid" | "done" = "mid"): RpcClient {
  const b = createMockBackend({ stage });
  b.play();
  return new RpcClient(createMemoryTransport(b));
}
