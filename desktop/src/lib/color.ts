/** True for a light background colour (`#rrggbb` or `rgb(...)`). Glow adds light, so on a light theme it would
 * wash memories and threads out to white: bloom stays off there, halos blend normally, threads draw darker. */
export function isLight(c: string): boolean {
  const hex = /^#([0-9a-f]{2})([0-9a-f]{2})([0-9a-f]{2})/i.exec(c.trim());
  const rgb = hex ? hex.slice(1).map(h => parseInt(h, 16)) : /rgba?\(\s*(\d+)[ ,]+(\d+)[ ,]+(\d+)/.exec(c)?.slice(1).map(Number);
  if (!rgb) return false;
  const [r, g, b] = rgb.map(v => v / 255);
  return 0.2126 * r + 0.7152 * g + 0.0722 * b > 0.5;
}

/** Whether the current theme's background is light (reads --bg). */
export const themeIsLight = () =>
  typeof document !== "undefined" && isLight(getComputedStyle(document.documentElement).getPropertyValue("--bg").trim());
