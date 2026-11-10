// Appearance lives on this computer (localStorage), not in the backend.
import { env } from "./env";

export type ThemeName = "ember" | "aretlyx" | "tide" | "paper";
export type Density = "comfortable" | "compact";
export type Appearance = {
  theme: ThemeName | "system";
  density: Density;
  fontScale: number;
  transcriptWidth: number;
  bubbleSize: number;
  bubbleEdge: "left" | "right";
  motion: "full" | "reduced";
  dock: "right" | "bottom";
  monoFont: string;
  /** The window bubble over other apps. */
  bubble: boolean;
  bubbleRing: "progress" | "off";
};

export const THEMES: ThemeName[] = ["ember", "aretlyx", "tide", "paper"];
export const DEFAULT_APPEARANCE: Appearance = {
  theme: "ember", density: "comfortable", fontScale: 1, transcriptWidth: 760,
  bubbleSize: env.BUBBLE_SIZE, bubbleEdge: env.BUBBLE_EDGE, motion: "full",
  dock: "right", monoFont: "JetBrains Mono", bubble: true, bubbleRing: "progress",
};
const STORE = "alpha-code-appearance";

export function loadAppearance(): Appearance {
  try {
    const raw = localStorage.getItem(STORE);
    if (!raw) return { ...DEFAULT_APPEARANCE };
    return { ...DEFAULT_APPEARANCE, ...(JSON.parse(raw) as Partial<Appearance>) };
  } catch {
    return { ...DEFAULT_APPEARANCE };
  }
}

export function saveAppearance(a: Appearance): void {
  try { localStorage.setItem(STORE, JSON.stringify(a)); } catch { /* storage blocked: keep it for this run only */ }
}

export function resolveTheme(t: Appearance["theme"]): ThemeName {
  if (t !== "system") return t;
  const light = typeof window.matchMedia === "function" && window.matchMedia("(prefers-color-scheme: light)").matches;
  return light ? "paper" : "ember";
}

export function applyAppearance(a: Appearance, root: HTMLElement = document.documentElement): void {
  for (const t of THEMES) root.classList.remove(`t-${t}`);
  root.classList.add(`t-${resolveTheme(a.theme)}`);
  root.dataset.density = a.density;
  root.dataset.motion = a.motion;
  root.dataset.dock = a.dock;
  root.style.setProperty("--font-scale", String(a.fontScale));
  root.style.setProperty("--transcript-w", `${a.transcriptWidth}px`);
  root.style.setProperty("--mono", `'${a.monoFont}',ui-monospace,monospace`);
}
