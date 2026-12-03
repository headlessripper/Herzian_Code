import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { useUi } from "@/store/ui";
import { renderApp, spyOnCall } from "@/test/harness";

vi.mock("@/native/hw", async orig => ({
  ...(await orig<typeof import("@/native/hw")>()),
  bridgeHardware: vi.fn(async () => ({
    host: "Dell", cpu: { name: "i7", cores: 8, threads: 16 }, ramMb: 16384, disks: [],
    gpus: [{ name: "NVIDIA T1200 Laptop GPU", vramMb: 6144, usedMb: 0, topProcess: null }],
  })),
}));

async function openCortex() {
  renderApp();
  await waitFor(() => expect(useUi.getState().route).toEqual({ view: "session", id: "csv" }));
  fireEvent.click(await screen.findByRole("button", { name: "Switch cortex" }));
  return screen.findByRole("dialog", { name: "Switch cortex" });
}

test("frontier rows without a key are disabled and say why", async () => {
  const dlg = await openCortex();
  expect(await within(dlg).findByRole("radio", { name: /Claude Opus 5\.5/ })).toBeDisabled();
  expect(within(dlg).getByRole("radio", { name: /Qwen3\.5-9B/ })).toBeEnabled();
  expect(within(dlg).getAllByText("needs an API key").length).toBeGreaterThan(0);
});

test("a pick applies at once, everywhere, and stays after the card closes", async () => {
  const dlg = await openCortex();
  const sw = spyOnCall("cortex.switch");
  fireEvent.click(await within(dlg).findByRole("radio", { name: /Qwen3\.5-9B/ }));
  await waitFor(() => expect(sw).toHaveBeenCalledWith({ sessionId: "csv", cortexId: "qwen3.5-9b", everywhere: true }));
  await waitFor(() => expect(within(dlg).getByRole("status")).toHaveTextContent(/Thinking with Qwen3\.5-9B everywhere/));
  fireEvent.click(within(dlg).getByRole("button", { name: "Done" }));
  await waitFor(() => expect(screen.queryByRole("dialog", { name: "Switch cortex" })).toBeNull());
  await waitFor(() => expect(screen.getByRole("button", { name: "Switch cortex" })).toHaveTextContent("Qwen3.5-9B"));
});

test("This session only switches just this session", async () => {
  const dlg = await openCortex();
  const sw = spyOnCall("cortex.switch");
  fireEvent.click(within(dlg).getByRole("button", { name: "This session only" }));
  fireEvent.click(await within(dlg).findByRole("radio", { name: /Qwen3\.5-9B/ }));
  await waitFor(() => expect(sw).toHaveBeenCalledWith({ sessionId: "csv", cortexId: "qwen3.5-9b" }));
});

test("model that does not fit is tagged", async () => {
  const dlg = await openCortex();
  const row = (name: RegExp) => within(dlg).getByRole("radio", { name }).closest("label") as HTMLElement;
  await waitFor(() => expect(within(row(/qwen3:8b/)).getByText("too big for this GPU")).toBeInTheDocument());
  expect(within(row(/qwen2\.5-coder:7b/)).getByText("fits this GPU")).toBeInTheDocument();
});

test("a frontier row is set up in place: key saved by the person, then it can be picked", async () => {
  const dlg = await openCortex();
  const setKey = spyOnCall("cortex.setKey");
  fireEvent.click(await within(dlg).findByRole("button", { name: "Set up Claude Opus 5.5" }));
  expect(within(dlg).getByText(/Create Key/)).toBeInTheDocument();
  fireEvent.change(within(dlg).getByLabelText("Claude Opus 5.5 API key"), { target: { value: "test-key" } });
  fireEvent.click(within(dlg).getByRole("button", { name: "Save key" }));
  await waitFor(() => expect(setKey).toHaveBeenCalledWith({ provider: "anthropic", key: "test-key" }));
  await waitFor(() => expect(within(dlg).getByRole("radio", { name: /Claude Opus 5\.5/ })).toBeEnabled());
});
