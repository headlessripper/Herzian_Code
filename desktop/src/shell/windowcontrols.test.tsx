import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import App from "@/App";
import { useAppearance } from "@/store/settings";
import { client, makeClient, renderApp } from "@/test/harness";

// The app runs frameless on the desktop: something must always let Nate move, minimize, maximize and close a window.
const win = vi.hoisted(() => ({ close: vi.fn(async () => {}), minimize: vi.fn(async () => {}), toggleMaximize: vi.fn(async () => {}),
  startDragging: vi.fn(async () => {}), isMaximized: vi.fn(async () => false), onResized: vi.fn(async () => () => {}) }));
vi.mock("@tauri-apps/api/window", () => ({ getCurrentWindow: () => win }));
vi.mock("@/native/tauri", async orig => ({ ...(await orig<typeof import("@/native/tauri")>()), isTauri: () => true }));
vi.mock("@/native/awake", () => ({ keepAwake: vi.fn(async () => true), onAwakeReleased: () => () => {} }));
vi.mock("@/native/notify", async orig => ({ ...(await orig<typeof import("@/native/notify")>()), useNotifications: () => {} }));

beforeEach(() => { for (const f of Object.values(win)) f.mockClear(); });

test("with the bubble hidden, the main window still has its controls", async () => {
  act(() => useAppearance.getState().update({ bubble: false }));
  renderApp();
  await screen.findAllByText("CSV importer: quoted newlines");
  fireEvent.click(await screen.findByRole("button", { name: "Close window" }));
  await waitFor(() => expect(win.close).toHaveBeenCalled());
  act(() => useAppearance.getState().update({ bubble: true }));
});

test("a pane in its own window has its controls", async () => {
  window.history.replaceState(null, "", "/?pane=tasks&session=csv");
  try {
    makeClient();
    render(<App client={client} />);
    fireEvent.click(await screen.findByRole("button", { name: "Minimize window" }));
    await waitFor(() => expect(win.minimize).toHaveBeenCalled());
  } finally { window.history.replaceState(null, "", "/"); }
});

test("the bubble keeps the window's controls in a Window sub-bubble of their own", async () => {
  renderApp();
  await screen.findAllByText("CSV importer: quoted newlines");
  const bubble = screen.getByRole("button", { name: /Herzian Code bubble/ });
  fireEvent.keyDown(bubble, { key: "Enter" });
  const sub = await screen.findByRole("button", { name: "Window" });
  expect(screen.queryByRole("button", { name: "Minimize" })).toBeNull();
  fireEvent.click(sub);
  fireEvent.click(await screen.findByRole("button", { name: "Minimize" }));
  await waitFor(() => expect(win.minimize).toHaveBeenCalled());
});
