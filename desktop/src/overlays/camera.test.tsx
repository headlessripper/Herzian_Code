import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { useUi } from "@/store/ui";
import { renderApp, spyOnCall, transport } from "@/test/harness";

const stop = vi.fn();
beforeEach(() => {
  stop.mockReset();
  Object.defineProperty(navigator, "mediaDevices", {
    configurable: true,
    value: {
      getUserMedia: vi.fn(async () => ({ getTracks: () => [{ stop }] })),
      enumerateDevices: vi.fn(async () => [{ kind: "videoinput", deviceId: "a", label: "Front" }]),
    },
  });
});

async function ready() {
  renderApp();
  await waitFor(() => expect(useUi.getState().route).toEqual({ view: "session", id: "csv" }));
}

test("the composer's camera button opens the camera, and closing it turns the camera off", async () => {
  await ready();
  fireEvent.click(await screen.findByRole("button", { name: /Add files, a screenshot/ }));
  fireEvent.click(await screen.findByRole("menuitem", { name: /Take a photo/ }));
  const dlg = await screen.findByRole("dialog", { name: "Camera" });
  await waitFor(() => expect(navigator.mediaDevices.getUserMedia).toHaveBeenCalled());
  expect(within(dlg).getByRole("button", { name: /Take photo/ })).toBeInTheDocument();
  fireEvent.click(within(dlg).getByRole("button", { name: "Close camera" }));
  expect(useUi.getState().overlay).toBeNull();
  await waitFor(() => expect(stop).toHaveBeenCalled());
});

test("a refused camera says how to allow it", async () => {
  (navigator.mediaDevices.getUserMedia as ReturnType<typeof vi.fn>).mockRejectedValueOnce(Object.assign(new Error("no"), { name: "NotAllowedError" }));
  await ready();
  act(() => useUi.getState().set({ overlay: "camera" }));
  expect(await screen.findByText(/Privacy > Camera/)).toBeInTheDocument();
});

test("Alpha's photo ask opens the camera with its words; Don't send answers the ask with nothing", async () => {
  await ready();
  const give = spyOnCall("picture.give");
  act(() => transport.push({ type: "notify", sessionId: "csv", title: "Alpha asked for a photo", body: "show me the wiring on the board.", camera: true, pictureId: "pic1" }));
  const dlg = await screen.findByRole("dialog", { name: "Camera" });
  expect(within(dlg).getByText("show me the wiring on the board.")).toBeInTheDocument();
  fireEvent.click(within(dlg).getByRole("button", { name: /Don.t send/ }));
  await waitFor(() => expect(give).toHaveBeenCalledWith({ sessionId: "csv", id: "pic1", path: "" }));
});
