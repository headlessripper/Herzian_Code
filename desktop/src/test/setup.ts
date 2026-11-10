import "@testing-library/jest-dom/vitest";

// The mock backend answers asynchronously, so store updates land outside act(); the tests wait for
// their effects with findBy/waitFor. Drop only that warning; every other console error still shows.
const error = console.error;
console.error = (...args: unknown[]) => {
  if (typeof args[0] === "string" && args[0].includes("not wrapped in act(")) return;
  error(...args);
};

// xterm.js draws on a canvas jsdom does not have. Tests get a stand-in that records what was written.
export const xtermWrites: string[] = [];
(globalThis as { __xtermWrites?: string[] }).__xtermWrites = xtermWrites;
vi.mock("@xterm/xterm", () => ({
  Terminal: class {
    cols = 80;
    rows = 24;
    open() {}
    loadAddon() {}
    write(s: string) { ((globalThis as { __xtermWrites?: string[] }).__xtermWrites ??= []).push(s); }
    onData() { return { dispose() {} }; }
    focus() {}
    dispose() {}
  },
}));
vi.mock("@xterm/addon-fit", () => ({ FitAddon: class { fit() {} } }));
vi.mock("@xterm/xterm/css/xterm.css", () => ({}));

// xyflow measures nodes with ResizeObserver and reads transforms through DOMMatrixReadOnly; jsdom has neither.
class RO { observe() {} unobserve() {} disconnect() {} }
if (!("ResizeObserver" in globalThis)) (globalThis as Record<string, unknown>).ResizeObserver = RO;
if (!("DOMMatrixReadOnly" in globalThis)) {
  (globalThis as Record<string, unknown>).DOMMatrixReadOnly = class { m22 = 1; constructor(t?: string) { const s = /scale\(([\d.]+)\)/.exec(t ?? ""); this.m22 = s ? Number(s[1]) : 1; } };
}

// The app folds side panels on narrow windows; tests run at the boards' 1440 px width unless they resize.
beforeEach(() => { if (typeof window !== "undefined") Object.defineProperty(window, "innerWidth", { configurable: true, writable: true, value: 1440 }); });
