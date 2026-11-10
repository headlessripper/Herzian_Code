import React from "react";
import ReactDOM from "react-dom/client";
import App from "./App";
import { env } from "./lib/env";
import { applyAppearance, loadAppearance } from "./lib/theme";
import { RpcClient } from "./rpc/client";
import { createWsTransport } from "./rpc/transport";
import "./styles/index.css";

applyAppearance(loadAppearance());

async function makeClient(): Promise<RpcClient> {
  const q = new URLSearchParams(location.search);
  if (import.meta.env.DEV && q.get("mock") === "inproc") {
    const { inprocClient } = await import("./dev/inproc");
    return inprocClient(q.get("stage") === "done" ? "done" : "mid");
  }
  return new RpcClient(createWsTransport(env.ALPHA_CODE_URL));
}

void makeClient().then(client => {
  ReactDOM.createRoot(document.getElementById("root")!).render(
    <React.StrictMode>
      <App client={client} />
    </React.StrictMode>,
  );
});
