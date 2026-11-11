import { fireEvent, screen, waitFor } from "@testing-library/react";
import { openSession } from "@/test/harness";

const writes = () => (globalThis as { __xtermWrites?: string[] }).__xtermWrites ?? [];

beforeEach(() => { writes().length = 0; });

describe("terminal pane", () => {
  it("Alpha's command is written as a banner", async () => {
    await openSession("csv", { speed: 40 });
    fireEvent.click(await screen.findByRole("button", { name: "Allow once" }));
    await waitFor(() => expect(writes().join("")).toContain("\x1b[2m▸ Alpha ran: uv pip install pytest-benchmark==5.1.0\x1b[0m"));
  });

  it("the command's output follows its banner", async () => {
    await openSession("csv", { speed: 40 });
    fireEvent.click(await screen.findByRole("button", { name: "Allow once" }));
    await waitFor(() => expect(writes().join("")).toContain("Successfully installed pytest-benchmark-5.1.0"));
  });

  it("commands Alpha ran before the pane opened are written when it opens", async () => {
    await openSession("csv");
    await waitFor(() => expect(writes().join("")).toContain("▸ Alpha ran: pytest -q tests"));
    expect(writes().join("")).toContain("1 failed, 11 passed");
  });

  it("browser fallback shows desktop app only", async () => {
    await openSession("csv");
    expect(await screen.findByText(/desktop app only/i)).toBeInTheDocument();
  });
});
