import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { useUi } from "@/store/ui";
import { renderApp, transport } from "@/test/harness";

const shot = vi.hoisted(() => ({
  shotCapture: vi.fn(async () => "/cache/shots/1.png"),
}));
vi.mock("@/native/shot", () => ({
  shotTargets: vi.fn(async () => [{ kind: "screen", id: 1, title: "Main (main)" }, { kind: "window", id: 7, title: "pytest · Windows Terminal" }]),
  shotCapture: shot.shotCapture,
  shotSave: vi.fn(async () => "/cache/shots/1-marked.png"),
  shotSrc: (p: string) => `asset://${p}`,
}));

async function ready() {
  renderApp();
  await waitFor(() => expect(useUi.getState().route).toEqual({ view: "session", id: "csv" }));
}

test("attach adds the path to the composer", async () => {
  await ready();
  act(() => useUi.getState().set({ overlay: "screenshot" }));
  const bar = await screen.findByRole("toolbar", { name: "Screenshot" });
  fireEvent.click(within(bar).getByRole("button", { name: "Full screen" }));
  await waitFor(() => expect(shot.shotCapture).toHaveBeenCalledWith("screen", 1));
  fireEvent.click(await within(bar).findByRole("button", { name: "Send to Alpha" }));
  await waitFor(() => expect(useUi.getState().attachments).toContain("/cache/shots/1.png"));
  expect(useUi.getState().overlay).toBeNull();
});

test("Alpha's ask opens the overlay with its words and Cancel", async () => {
  await ready();
  act(() => transport.push({ type: "notify", sessionId: "csv", title: "Alpha asked for a screenshot", body: "show me where the API test fails.", screenshot: true }));
  expect(await screen.findByText(/Alpha asked for a screenshot/)).toBeInTheDocument();
  expect(screen.getByText(/show me where the API test fails\./)).toBeInTheDocument();
  fireEvent.click(within(screen.getByRole("toolbar", { name: "Screenshot" })).getByRole("button", { name: "Cancel" }));
  expect(useUi.getState().overlay).toBeNull();
});
