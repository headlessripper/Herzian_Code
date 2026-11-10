import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { openSession, spyOnCall } from "@/test/harness";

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
  it("blocked event shows allow prompt", async () => {
    await openBrowser();
    const set = spyOnCall("settings.set");
    nb.blocked.forEach(cb => cb("https://evil.example/login"));
    expect(await screen.findByText("Not on the allowed sites list")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Allow this site" }));
    const dlg = screen.getByRole("dialog");
    expect(within(dlg).getByText(/evil\.example/)).toBeInTheDocument();
    fireEvent.click(within(dlg).getByRole("button", { name: "Allow" }));
    await waitFor(() => expect(set).toHaveBeenCalledWith({ key: "code.allowedSites", value: ["localhost", "docs.python.org", "github.com", "evil.example"] }));
  });

  it("bounds follow pane resize", async () => {
    await openBrowser();
    const host = screen.getByTestId("browser-host");
    host.getBoundingClientRect = () => ({ x: 980, y: 120, left: 980, top: 120, width: 460, height: 600, right: 1440, bottom: 720, toJSON() {} }) as DOMRect;
    observed.forEach(cb => cb([], {} as ResizeObserver));
    await waitFor(() => expect(nb.browserBounds).toHaveBeenLastCalledWith("csv", { x: 980, y: 120, w: 460, h: 600 }));
  });
});
