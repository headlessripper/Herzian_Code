// Every tunable of the app, read once. Values come from desktop/.env (Vite); these are the code defaults.
const e = import.meta.env;
const num = (v: unknown, d: number) => (v !== undefined && v !== "" && Number.isFinite(Number(v)) ? Number(v) : d);

export const env = {
  ALPHA_CODE_URL: (e.VITE_ALPHA_CODE_URL as string | undefined) || "ws://127.0.0.1:7841",
  RPC_TIMEOUT_MS: num(e.VITE_ALPHA_CODE_RPC_TIMEOUT_MS, 15000),
  RECONNECT_MAX_MS: num(e.VITE_ALPHA_CODE_RECONNECT_MAX_MS, 10000),
  FILE_VIEW_MAX_BYTES: num(e.VITE_ALPHA_CODE_FILE_VIEW_MAX_BYTES, 1048576),
  USER_NAME: (e.VITE_ALPHA_CODE_USER_NAME as string | undefined) || "Nate",
  FILE_TREE_DEPTH: num(e.VITE_ALPHA_CODE_FILE_TREE_DEPTH, 8),
  TERM_SCROLLBACK: num(e.VITE_ALPHA_CODE_TERM_SCROLLBACK, 10000),
};
