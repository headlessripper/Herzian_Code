import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { BootScreen } from "./BootGate";

describe("boot screen", () => {
  it("shows the first-run download with a progress bar and how much is left", () => {
    render(<BootScreen status={{ ready: false, stage: "Downloading the chat specialist (1 of 2)",
      progress: { message: "", file: "LFM2.5-350M-Q8_0.gguf", done: 409_000_000, total: 1_018_368_224, error: "" } }} />);
    expect(screen.getByText("Downloading the chat specialist (1 of 2)")).toBeTruthy();
    const bar = screen.getByRole("progressbar", { name: "Model download" });
    expect(bar.getAttribute("aria-valuenow")).toBe("40");
    expect(screen.getByText(/409 of 1,018 MB/)).toBeTruthy();
    expect(screen.getByText(/This happens once/)).toBeTruthy();
  });

  it("says why a download failed", () => {
    render(<BootScreen status={{ ready: false, stage: "Could not download the code-search embedder; Herzian will try again next time",
      progress: { message: "", file: "x", done: 0, total: 10, error: "Qwen3-Embedding-0.6B-Q8_0.gguf: no network" } }} />);
    expect(screen.getByText(/no network/)).toBeTruthy();
  });

  it("shows only the stage while the mind loads", () => {
    render(<BootScreen status={{ ready: false, stage: "loading Alpha's memory" }} />);
    expect(screen.getByText("Loading Alpha's memory")).toBeTruthy();
    expect(screen.queryByRole("progressbar")).toBeNull();
  });
});
