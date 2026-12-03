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
    fireEvent.change(within(insp).getByLabelText("Context length"), { target: { value: "32768" } });   // saved as it changes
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
    const detail = await screen.findByRole("dialog", { name: "unsloth/Qwen3.5-9B-GGUF" });
    expect(await within(detail).findByText("vision projector")).toBeTruthy();
    fireEvent.click(within(detail).getByRole("button", { name: "Download Qwen3.5-9B-Q8_0.gguf" }));
    // the download goes through the bubble's download manager
    expect(await screen.findByRole("dialog", { name: "Downloads" })).toBeTruthy();
    fireEvent.click(await within(detail).findByRole("button", { name: "Open in My models" }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "unsloth/Qwen3.5-9B-GGUF" })).toBeNull());
    const list = await screen.findByRole("list", { name: "Models on this computer" });
    await waitFor(() => expect(within(list).getAllByRole("listitem")).toHaveLength(3));
  });

  it("the store opens on what's trending, filters, and marks the build that fits the GPU", async () => {
    await openModels();
    const search = spyOnCall("models.search");
    fireEvent.click(screen.getByRole("button", { name: "Discover" }));
    const list = await screen.findByRole("list", { name: "Hugging Face models" });
    await waitFor(() => expect(within(list).getAllByRole("listitem")).toHaveLength(2));
    expect(search).toHaveBeenCalledWith(expect.objectContaining({ sort: "trending" }));
    fireEvent.click(screen.getByRole("button", { name: "Sees images" }));
    await waitFor(() => expect(within(list).getAllByRole("listitem")).toHaveLength(1));
    fireEvent.click(screen.getByRole("tab", { name: "Most liked" }));
    await waitFor(() => expect(search).toHaveBeenCalledWith(expect.objectContaining({ sort: "likes", vision: true })));
    fireEvent.click(within(list).getByText("Qwen3.5-9B-GGUF"));
    const detail = await screen.findByRole("dialog", { name: "unsloth/Qwen3.5-9B-GGUF" });
    expect(await within(detail).findByText("★ Best for your GPU")).toBeTruthy();
    expect(await within(detail).findByText("apache-2.0")).toBeTruthy();
    // the card shows by itself, as rendered Markdown: headings, tables, code
    const card = within(detail).getByRole("region", { name: "Model card" });
    expect(await within(card).findByRole("heading", { name: "A nine-billion parameter model" })).toBeTruthy();
    expect(within(card).getByRole("table")).toBeTruthy();
    expect(within(card).getByRole("img", { name: "Qwen banner" }).getAttribute("src")).toBe("https://huggingface.co/unsloth/Qwen3.5-9B-GGUF/resolve/main/banner.png");
    expect(card.querySelector("pre code")?.textContent).toContain("llama-server -m");
    fireEvent.keyDown(window, { key: "Escape" });
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "unsloth/Qwen3.5-9B-GGUF" })).toBeNull());
  });

  it("a download can be paused and resumed", async () => {
    await openModels();
    fireEvent.click(screen.getByRole("button", { name: "Discover" }));
    fireEvent.click(await screen.findByText("Qwen3.5-9B-GGUF"));
    const pause = spyOnCall("models.pause");
    const { client } = await import("@/test/harness");
    const real = client.call.bind(client);
    vi.spyOn(client, "call").mockImplementation(((m: string, p: unknown) => (m === "models.download"
      ? real(m as never, p as never).then(d => real("models.pause" as never, { id: (d as { id: string }).id } as never))
      : real(m as never, p as never))) as never);
    fireEvent.click(await screen.findByRole("button", { name: "Download Qwen3.5-9B-Q8_0.gguf" }));
    const panel = await screen.findByRole("dialog", { name: "Downloads" });
    fireEvent.click(await within(panel).findByRole("button", { name: "Resume Qwen3.5-9B-Q8_0.gguf" }));
    expect(pause).toHaveBeenCalled();
    expect(await screen.findByRole("button", { name: "Open in My models" })).toBeTruthy();
    expect(await within(panel).findByRole("button", { name: "Show Qwen3.5-9B-Q8_0.gguf in Models" })).toBeTruthy();
  });

  it("a Hugging Face token goes to the credential store, never shown back", async () => {
    await openModels();
    fireEvent.click(screen.getByRole("button", { name: "Discover" }));
    const set = spyOnCall("settings.set");
    fireEvent.click(await screen.findByRole("button", { name: "Add Hugging Face token" }));
    fireEvent.change(screen.getByLabelText("Hugging Face token"), { target: { value: "hf_example" } });
    fireEvent.click(screen.getByRole("button", { name: "Save" }));
    await waitFor(() => expect(set).toHaveBeenCalledWith({ key: "apiKey.huggingface", value: "hf_example" }));
    expect(await screen.findByRole("status", { name: "Hugging Face token connected" })).toBeTruthy();
    expect(screen.queryByDisplayValue("hf_example")).toBeNull();
  });

  it("the server log shows llama-server's output", async () => {
    await openModels();
    fireEvent.click(screen.getByRole("button", { name: "Load Qwen3.5-9B" }));
    await screen.findByRole("status", { name: /Running/ });
    fireEvent.click(screen.getByRole("button", { name: "Server log" }));
    await waitFor(() => expect(screen.getByLabelText("Server log").textContent).toContain("server is listening"));
    fireEvent.click(screen.getByRole("button", { name: "Network" }));
    await waitFor(() => expect(screen.getByLabelText("Network log").textContent).toContain("/v1/chat/completions"));
    fireEvent.click(screen.getByRole("button", { name: "Specialists" }));
    await waitFor(() => expect(screen.getByLabelText("Specialists log").textContent).toContain("[embed]"));
    fireEvent.click(screen.getByRole("button", { name: "Everything else" }));
    await waitFor(() => expect(screen.getByLabelText("Everything else log").textContent).toContain("[stdout]"));
  });

  it("routing shows which backend serves each role and how it has judged", async () => {
    await openModels();
    fireEvent.click(screen.getByRole("button", { name: "Routing" }));
    const role = await screen.findByRole("region", { name: "Role summarize" });
    expect(role.textContent).toContain("Summarize");
    expect(role.textContent).toContain("specialist");
    expect(within(role).getByLabelText("Tries, in order").textContent).toContain("Chat specialistThe cortexBuilt-in rules");
    expect(within(role).getByRole("table").textContent).toContain("81%");
    expect(screen.getByRole("region", { name: "Role review" }).textContent).toContain("Not available yet");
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

  it("refreshes by itself when the window comes back", async () => {
    await openModels();
    const list = spyOnCall("models.list");
    await act(async () => { window.dispatchEvent(new Event("focus")); });
    await waitFor(() => expect(list).toHaveBeenCalled());
  });

  it("sizes say where a run lands", () => {
    expect(gb(5420)).toBe("5.3 GB");
    expect(fit(5000, 8188).text).toBe("Fits in GPU");
    expect(fit(10000, 8188).text).toBe("Partly on GPU");
    expect(fit(30000, 8188).tone).toBe("r");
    expect(fit(3000, 0).text).toBe("CPU only");
  });
});
