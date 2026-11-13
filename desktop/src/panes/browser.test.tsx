import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { openSession } from "@/test/harness";

const nb = vi.hoisted(() => ({
  blocked: [] as ((url: string) => void)[],
  browserAvailable: vi.fn(() => true),
  browserOpen: vi.fn(async () => {}),
  browserNavigate: vi.fn(async () => {}),
  browserBounds: vi.fn(async () => {}),
  browserHide: vi.fn(async () => {}),
  browserClose: vi.fn(async () => {}),
  browserHistory: vi.fn(async () => {}),
  onBrowserBlocked: vi.fn((_s: string, cb: (url: string) => void) => { nb.blocked.push(cb); return () => {}; }),
  onBrowserUrl: vi.fn(() => () => {}),
}));
vi.mock("@/native/browser", () => nb);

let observed: ResizeObserverCallback[] = [];
class RO {
  constructor(cb: ResizeObserverCallback) { observed.push(cb); }
  observe() {}
  disconnect() {}
  unobserve() {}
}

beforeEach(() => {
  observed = [];
  nb.blocked.length = 0;
  vi.stubGlobal("ResizeObserver", RO);
});
afterEach(() => vi.unstubAllGlobals());

async function openBrowser() {
  await openSession("csv");
  fireEvent.click(within(screen.getByRole("navigation", { name: "Panes" })).getByRole("button", { name: "Browser" }));
  await waitFor(() => expect(nb.browserOpen).toHaveBeenCalled());
}

describe("browser pane", () => {
  it("any site opens, and words in the address bar search the web", async () => {
    await openBrowser();
    const addr = screen.getByRole("textbox", { name: "Address" });
    fireEvent.change(addr, { target: { value: "example.org/page" } });
    fireEvent.keyDown(addr, { key: "Enter" });
    await waitFor(() => expect(nb.browserNavigate).toHaveBeenLastCalledWith("csv", "https://example.org/page"));
    fireEvent.change(addr, { target: { value: "animated clock html" } });
    fireEvent.keyDown(addr, { key: "Enter" });
    await waitFor(() => expect(nb.browserNavigate).toHaveBeenLastCalledWith("csv", "https://duckduckgo.com/?q=animated%20clock%20html"));
    expect((nb.browserOpen.mock.calls[0] as unknown[])[3]).toEqual(["*"]);
  });

  it("a page that cannot open says so", async () => {
    await openBrowser();
    nb.blocked.forEach(cb => cb("https://down.example/"));
    expect(await screen.findByRole("alert")).toHaveTextContent("Could not open https://down.example/");
  });

  it("bounds follow pane resize", async () => {
    await openBrowser();
    const host = screen.getByTestId("browser-host");
    host.getBoundingClientRect = () => ({ x: 980, y: 120, left: 980, top: 120, width: 460, height: 600, right: 1440, bottom: 720, toJSON() {} }) as DOMRect;
    observed.forEach(cb => cb([], {} as ResizeObserver));
    await waitFor(() => expect(nb.browserBounds).toHaveBeenLastCalledWith("csv", { x: 980, y: 120, w: 460, h: 600 }));
  });
});
