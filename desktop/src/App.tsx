import { PaneWindow, paneFromUrl } from "@/panes/PaneWindow";
import { BackendProvider } from "@/rpc/BackendProvider";
import type { RpcClient } from "@/rpc/client";
import { AppFrame } from "@/shell/AppFrame";
import { BootGate } from "@/shell/BootGate";

/** The whole app over one backend client (built in main.tsx; tests pass their own). `?pane=` renders one pane alone. */
export default function App({ client }: { client: RpcClient }) {
  const only = paneFromUrl(window.location.search);
  return (
    <BackendProvider client={client}>
      <BootGate>{only ? <PaneWindow pane={only.pane} sessionId={only.sessionId} /> : <AppFrame />}</BootGate>
    </BackendProvider>
  );
}
