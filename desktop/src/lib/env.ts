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
  /** Appearance defaults for the bubble until Settings sets them. */
  BUBBLE_SIZE: num(e.VITE_ALPHA_CODE_BUBBLE_SIZE, 60),
  BUBBLE_EDGE: ((e.VITE_ALPHA_CODE_BUBBLE_EDGE as string | undefined) === "left" ? "left" : "right") as "left" | "right",
  /** Below these window widths a side panel folds by itself (and unfolds when the window widens again). */
  FOLD_SIDEBAR_BELOW: num(e.VITE_ALPHA_CODE_FOLD_SIDEBAR_BELOW, 1180),
  FOLD_DOCK_BELOW: num(e.VITE_ALPHA_CODE_FOLD_DOCK_BELOW, 1040),
  FOLD_INSPECTOR_BELOW: num(e.VITE_ALPHA_CODE_FOLD_INSPECTOR_BELOW, 1100),
  /** The 3D memory graph: node size, simulation ticks (small / past 2,000 memories), camera distance and flight time. */
  MEM3D_NODE_SIZE: num(e.VITE_ALPHA_CODE_MEM3D_NODE_SIZE, 3),
  MEM3D_COOLDOWN: num(e.VITE_ALPHA_CODE_MEM3D_COOLDOWN, 200),
  MEM3D_COOLDOWN_LARGE: num(e.VITE_ALPHA_CODE_MEM3D_COOLDOWN_LARGE, 80),
  /** Above this many memories the 3D graph draws lighter: coarse spheres, no particles, a short layout. */
  MEM3D_LARGE: num(e.VITE_ALPHA_CODE_MEM3D_LARGE, 1500),
  /** Sphere detail (segments) for a normal and a large memory. */
  MEM3D_RESOLUTION: num(e.VITE_ALPHA_CODE_MEM3D_RESOLUTION, 16),
  MEM3D_RESOLUTION_LARGE: num(e.VITE_ALPHA_CODE_MEM3D_RESOLUTION_LARGE, 6),
  MEM3D_FOCUS_DISTANCE: num(e.VITE_ALPHA_CODE_MEM3D_FOCUS_DISTANCE, 180),
  MEM3D_FLY_MS: num(e.VITE_ALPHA_CODE_MEM3D_FLY_MS, 900),
  /** How many memories carry a label from the start (the strongest), and how long a label may run. */
  MEM3D_LABELS: num(e.VITE_ALPHA_CODE_MEM3D_LABELS, 14),
  MEM3D_LABEL_CHARS: num(e.VITE_ALPHA_CODE_MEM3D_LABEL_CHARS, 32),
  MEM3D_LINK_OPACITY: num(e.VITE_ALPHA_CODE_MEM3D_LINK_OPACITY, 0.3),
  /** How long a toast stays up. */
  TOAST_MS: num(e.VITE_ALPHA_CODE_TOAST_MS, 6000),
  TERM_SCROLLBACK: num(e.VITE_ALPHA_CODE_TERM_SCROLLBACK, 10000),
};
