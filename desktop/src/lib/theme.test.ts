import { applyAppearance, DEFAULT_APPEARANCE, loadAppearance } from "./theme";

afterEach(() => vi.restoreAllMocks());

test("applies theme class and vars", () => {
  applyAppearance({ ...DEFAULT_APPEARANCE, theme: "tide", density: "compact", transcriptWidth: 680 });
  const r = document.documentElement;
  expect(r.classList.contains("t-tide")).toBe(true);
  expect(r.classList.contains("t-ember")).toBe(false);
  expect(r.dataset.density).toBe("compact");
  expect(r.style.getPropertyValue("--transcript-w")).toBe("680px");
});

test("switching theme removes the previous class", () => {
  applyAppearance({ ...DEFAULT_APPEARANCE, theme: "aretlyx" });
  applyAppearance({ ...DEFAULT_APPEARANCE, theme: "ember" });
  const c = document.documentElement.classList;
  expect(c.contains("t-ember")).toBe(true);
  expect(c.contains("t-aretlyx")).toBe(false);
});

test("system follows prefers-color-scheme", () => {
  window.matchMedia = ((q: string) => ({ matches: q.includes("light") })) as unknown as typeof window.matchMedia;
  applyAppearance({ ...DEFAULT_APPEARANCE, theme: "system" });
  expect(document.documentElement.classList.contains("t-paper")).toBe(true);
});

test("load survives blocked storage", () => {
  vi.spyOn(Storage.prototype, "getItem").mockImplementation(() => { throw new Error("blocked"); });
  expect(loadAppearance()).toEqual(DEFAULT_APPEARANCE);
});

test("save then load round-trips", () => {
  const a = { ...DEFAULT_APPEARANCE, theme: "paper" as const, bubbleEdge: "left" as const };
  saveAppearanceForTest(a);
  expect(loadAppearance()).toEqual(a);
});

import { saveAppearance as saveAppearanceForTest } from "./theme";
