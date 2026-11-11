// Models: Alpha's own model runner. The models on this computer, how each runs, Hugging Face downloads, the log.
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { useUi } from "@/store/ui";
import { renderApp, spyOnCall } from "@/test/harness";
import { fit, gb } from "./ModelsCanvas";

async function openModels() {
  renderApp({ speed: 100 });
  await screen.findAllByText("CSV importer: quoted newlines");
  fireEvent.click(screen.getByRole("button", { name: "Models" }));
  await screen.findByRole("list", { name: "Models on this computer" });
}

describe("models page", () => {
  it("is in the rail and lists the models on this computer with what they need", async () => {
    await openModels();
    const list = screen.getByRole("list", { name: "Models on this computer" });
    expect(within(list).getAllByRole("listitem")).toHaveLength(2);
    expect(within(list).getByText("Qwen3.5-9B")).toBeTruthy();
    expect(within(list).getAllByText("Q4_K_M").length).toBe(2);
    expect(screen.getByText("llama.cpp")).toBeTruthy();
    expect(screen.getByText(/NVIDIA GeForce RTX 4060/)).toBeTruthy();
    expect(screen.getByRole("status", { name: "No model running" })).toBeTruthy();
  });

  it("loads a model with its settings and shows it running, then ejects it", async () => {
    await openModels();
    const start = spyOnCall("models.start");
    fireEvent.click(screen.getByRole("button", { name: "Load Qwen3.5-9B" }));
    await screen.findByRole("status", { name: /Running Qwen3.5-9B-Q4_K_M · :8080/ });
    expect(start).toHaveBeenCalledWith({ path: expect.stringContaining("Qwen3.5-9B-Q4_K_M.gguf"), settings: undefined });
    fireEvent.click(screen.getByRole("button", { name: "Eject Qwen3.5-9B" }));
    await screen.findByRole("status", { name: "No model running" });
  });

  it("run settings change the memory estimate and are saved per model", async () => {
    await openModels();
    fireEvent.click(screen.getByText("Deepseek-R1-Distill-Llama-8B"));
    const insp = await screen.findByRole("complementary", { name: "Inspector" });
    await within(insp).findByText("Run settings");
    await within(insp).findByText("KV cache at 8k");
    fireEvent.change(within(insp).getByLabelText("Context length"), { target: { value: "32768" } });
    await within(insp).findByText("KV cache at 32k");
    await waitFor(() => expect(within(insp).getByLabelText("Memory estimate").textContent).toContain("4.0 GB"));
    const save = spyOnCall("models.settings");
    fireEvent.click(within(insp).getByRole("button", { name: "Save" }));
    await waitFor(() => expect(save).toHaveBeenCalledWith({ path: expect.stringContaining("DeepSeek"), patch: expect.objectContaining({ context: 32768 }) }));
    fireEvent.click(within(insp).getByRole("button", { name: "More settings" }));
    expect(within(insp).getByLabelText("Port")).toBeTruthy();
    expect(within(insp).getByLabelText("Extra llama-server arguments")).toBeTruthy();
  });

  it("finds a model on Hugging Face and downloads it into My models", async () => {
    await openModels();
    fireEvent.click(screen.getByRole("button", { name: "Discover" }));
    fireEvent.change(screen.getByLabelText("Search Hugging Face"), { target: { value: "qwen" } });
    fireEvent.click(screen.getByRole("button", { name: "Search" }));
    fireEvent.click(await screen.findByText("Qwen3.5-9B-GGUF"));
    expect(await screen.findByText("vision projector")).toBeTruthy();
    fireEvent.click(screen.getByRole("button", { name: "Download Qwen3.5-9B-Q8_0.gguf" }));
    fireEvent.click(await screen.findByRole("button", { name: "Open in My models" }));
    const list = await screen.findByRole("list", { name: "Models on this computer" });
    await waitFor(() => expect(within(list).getAllByRole("listitem")).toHaveLength(3));
  });

  it("the server log shows llama-server's output", async () => {
    await openModels();
    fireEvent.click(screen.getByRole("button", { name: "Load Qwen3.5-9B" }));
    await screen.findByRole("status", { name: /Running/ });
    fireEvent.click(screen.getByRole("button", { name: "Server log" }));
    await waitFor(() => expect(screen.getByLabelText("Server log").textContent).toContain("server is listening"));
  });

  it("with no cortex, a new session offers to load a model", async () => {
    renderApp({ speed: 100 });
    await screen.findAllByText("CSV importer: quoted newlines");
    const { client } = await import("@/test/harness");
    const real = client.call.bind(client);
    vi.spyOn(client, "call").mockImplementation(((m: string, p: unknown) => (m === "cortex.list" ? Promise.resolve([]) : real(m as never, p as never))) as never);
    act(() => useUi.getState().go({ view: "session", id: "csv" }));
    act(() => useUi.getState().go({ view: "new" }));
    const load = await screen.findAllByRole("button", { name: /Load a model/ });
    fireEvent.click(load[0]);
    expect(useUi.getState().route.view).toBe("models");
  });

  it("sizes say where a run lands", () => {
    expect(gb(5420)).toBe("5.3 GB");
    expect(fit(5000, 8188).text).toBe("Fits in GPU");
    expect(fit(10000, 8188).text).toBe("Partly on GPU");
    expect(fit(30000, 8188).tone).toBe("r");
    expect(fit(3000, 0).text).toBe("CPU only");
  });
});
