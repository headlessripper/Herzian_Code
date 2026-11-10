import { readFileSync } from "node:fs";
import { resolve } from "node:path";
import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { useUi } from "@/store/ui";
import { renderApp, spyOnCall } from "@/test/harness";

async function openNew() {
  renderApp();
  await screen.findAllByText("CSV importer: quoted newlines");
  act(() => useUi.getState().go({ view: "new" }));
  return screen.findByRole("heading", { name: "What should I work on?" });
}

describe("new session", () => {
  it("create sends objective, project, cortex and mode and opens the session", async () => {
    await openNew();
    const create = spyOnCall("session.create");
    fireEvent.click(await screen.findByRole("button", { name: /^Project csvio/ }));
    fireEvent.click(screen.getByRole("button", { name: /^Permission mode/ }));
    fireEvent.click(screen.getByRole("menuitem", { name: "Plan" }));
    fireEvent.change(screen.getByLabelText("Objective"), { target: { value: "Make the importer stream" } });
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith({ objective: "Make the importer stream", project: "csvio", cortexId: "qwen2.5-coder:7b", mode: "plan" }));
    await waitFor(() => expect(useUi.getState().route).toMatchObject({ view: "session" }));
    await waitFor(() => expect(document.querySelector(".mission")).not.toBeNull());
  });

  it("constraints remembered for the project show, can be dropped, and travel with the new session", async () => {
    await openNew();
    const create = spyOnCall("session.create");
    fireEvent.click(await screen.findByRole("button", { name: /^Project Alpha_Project/ }));
    expect(await screen.findByText("remembered for this project")).toBeInTheDocument();
    expect(screen.getByText("Done when: tests pass")).toBeInTheDocument();
    fireEvent.click(await screen.findByRole("button", { name: "Drop constraint: every tunable lives in .env" }));
    fireEvent.change(screen.getByLabelText("Objective"), { target: { value: "Tidy the config" } });
    fireEvent.click(screen.getByRole("button", { name: "Start" }));
    await waitFor(() => expect(create).toHaveBeenCalledWith(expect.objectContaining({ project: "Alpha_Project", constraints: ["LF line endings"] })));
  });

  it("empty objective keeps Start disabled", async () => {
    await openNew();
    const start = screen.getByRole("button", { name: "Start" });
    expect(start).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Objective"), { target: { value: "   " } });
    expect(start).toBeDisabled();
    fireEvent.change(screen.getByLabelText("Objective"), { target: { value: "x" } });
    expect(start).toBeEnabled();
  });

  it("reduced motion renders no orbit animation", async () => {
    const css = ["src/styles/ac.css", "src/styles/app.css"].map(f => readFileSync(resolve(__dirname, "../..", f), "utf8")).join("\n");
    const style = document.createElement("style");
    style.textContent = css;
    document.head.appendChild(style);
    try {
      await openNew();
      const orbit = document.querySelector(".orbit") as HTMLElement;
      expect(orbit).not.toBeNull();
      expect(getComputedStyle(orbit).getPropertyValue("animation-name")).toBe("ac-orbit");
      document.documentElement.dataset.motion = "reduced";
      expect(getComputedStyle(orbit).getPropertyValue("animation-name")).toBe("none");
    } finally {
      delete document.documentElement.dataset.motion;
      style.remove();
    }
  });
});
