import { createContext, useContext, useSyncExternalStore, type ReactNode } from "react";
import type { ConnState, RpcClient } from "./client";

const Ctx = createContext<RpcClient | null>(null);

export function BackendProvider({ client, children }: { client: RpcClient; children: ReactNode }) {
  return <Ctx.Provider value={client}>{children}</Ctx.Provider>;
}

export function useBackend(): RpcClient {
  const c = useContext(Ctx);
  if (!c) throw new Error("useBackend outside BackendProvider");
  return c;
}

export function useConnection(): ConnState {
  const c = useBackend();
  return useSyncExternalStore(cb => c.onState(cb), () => c.state);
}
