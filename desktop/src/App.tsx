import { BackendProvider } from "@/rpc/BackendProvider";
import type { RpcClient } from "@/rpc/client";
import { AppFrame } from "@/shell/AppFrame";

/** The whole app over one backend client (built in main.tsx; tests pass their own). */
export default function App({ client }: { client: RpcClient }) {
  return (
    <BackendProvider client={client}>
      <AppFrame />
    </BackendProvider>
  );
}
