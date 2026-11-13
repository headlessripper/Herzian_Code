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
  /** On a light theme threads draw darker and as thin tubes, so they read against the paper. */
  MEM3D_LINK_OPACITY_LIGHT: num(e.VITE_ALPHA_CODE_MEM3D_LINK_OPACITY_LIGHT, 0.75),
  MEM3D_LINK_WIDTH_LIGHT: num(e.VITE_ALPHA_CODE_MEM3D_LINK_WIDTH_LIGHT, 0.35),
  /** Bloom glow (strength, radius, threshold); off past MEM3D_LARGE memories. */
  MEM3D_BLOOM: num(e.VITE_ALPHA_CODE_MEM3D_BLOOM, 1.1),
  MEM3D_BLOOM_RADIUS: num(e.VITE_ALPHA_CODE_MEM3D_BLOOM_RADIUS, 0.55),
  MEM3D_BLOOM_THRESHOLD: num(e.VITE_ALPHA_CODE_MEM3D_BLOOM_THRESHOLD, 0.12),
  /** After this many idle seconds the graph turns slowly by itself (radians per second). */
  MEM3D_ORBIT_IDLE_S: num(e.VITE_ALPHA_CODE_MEM3D_ORBIT_IDLE_S, 6),
  MEM3D_ORBIT_SPEED: num(e.VITE_ALPHA_CODE_MEM3D_ORBIT_SPEED, 0.08),
  /** One breath of a recalled memory's glow (ms), and how long a newborn memory's flare lasts. */
  MEM3D_PULSE_MS: num(e.VITE_ALPHA_CODE_MEM3D_PULSE_MS, 1800),
  MEM3D_BIRTH_MS: num(e.VITE_ALPHA_CODE_MEM3D_BIRTH_MS, 3000),
  /** How hard the Clusters and Time layouts pull memories to their place, and how deep the time axis runs. */
  MEM3D_ANCHOR_PULL: num(e.VITE_ALPHA_CODE_MEM3D_ANCHOR_PULL, 0.08),
  MEM3D_CLUSTER_RADIUS: num(e.VITE_ALPHA_CODE_MEM3D_CLUSTER_RADIUS, 160),
  MEM3D_TIME_DEPTH: num(e.VITE_ALPHA_CODE_MEM3D_TIME_DEPTH, 600),
  /** While the memory canvas is open, how often it re-reads memory to show what Alpha just stored. */
  MEM_REFRESH_MS: num(e.VITE_ALPHA_CODE_MEM_REFRESH_MS, 15000),
  /** Auto refresh: how often every open page re-reads its data (0 = only on focus, reconnect and events). */
  AUTO_REFRESH_MS: num(e.VITE_ALPHA_CODE_AUTO_REFRESH_MS, 10000),
  /** How long a toast stays up. */
  TOAST_MS: num(e.VITE_ALPHA_CODE_TOAST_MS, 6000),
  TERM_SCROLLBACK: num(e.VITE_ALPHA_CODE_TERM_SCROLLBACK, 10000),
  /** While Alpha boots: how often to ask whether it is ready, and how long a call may wait for it. */
  BOOT_POLL_MS: num(e.VITE_ALPHA_CODE_BOOT_POLL_MS, 500),
  BOOT_WAIT_MS: num(e.VITE_ALPHA_CODE_BOOT_WAIT_MS, 180000),
  /** How often the Bridge and This PC panels re-read the machine while open. */
  BRIDGE_POLL_MS: num(e.VITE_ALPHA_CODE_BRIDGE_POLL_MS, 2000),
  PROJECTS_POLL_MS: num(e.VITE_ALPHA_CODE_PROJECTS_POLL_MS, 8000),
};
