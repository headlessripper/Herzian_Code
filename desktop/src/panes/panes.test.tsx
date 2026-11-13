import { act, fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import App from "@/App";
import type { BgTask } from "@/contract/types";
import { applyEvent } from "@/store/events";
import { useSettings } from "@/store/settings";
import { useUi } from "@/store/ui";
import { makeClient, openSession, spyOnCall } from "@/test/harness";

const tab = (name: string) => within(screen.getByRole("navigation", { name: "Panes" })).getByRole("button", { name });

describe("pane dock", () => {
  it("dock tabs follow the board order", async () => {
    await openSession("csv");
    const tabs = within(screen.getByRole("navigation", { name: "Panes" })).getAllByRole("button");
    expect(tabs.map(t => t.getAttribute("aria-label"))).toEqual(["Terminal", "Changes", "Browser", "Files", "Tasks", "Side chat"]);
  });

  it("every pane, the Browser too, can open in its own window", async () => {
    await openSession("csv");
    const open = vi.spyOn(window, "open").mockImplementation(() => null);
    fireEvent.contextMenu(tab("Browser"));
    fireEvent.click(screen.getByRole("menuitem", { name: "Open in its own window" }));
    await waitFor(() => expect(open).toHaveBeenCalled());
    fireEvent.contextMenu(tab("Tasks"));
    expect(screen.getByRole("menuitem", { name: "Open in its own window" })).toBeEnabled();
    open.mockRestore();
  });

  it("the dock maximizes over the conversation and restores", async () => {
    await openSession("csv");
    fireEvent.click(screen.getByRole("button", { name: "Maximize panes" }));
    expect(document.querySelector(".session-main")).toHaveStyle({ display: "none" });
    fireEvent.click(screen.getByRole("button", { name: "Restore panes" }));
    expect(document.querySelector(".session-main")).not.toHaveStyle({ display: "none" });
  });

  it("split shows two panes", async () => {
    await openSession("csv");
    fireEvent.contextMenu(tab("Tasks"));
    fireEvent.click(screen.getByRole("menuitem", { name: "Split" }));
    expect(screen.getByRole("region", { name: "Terminal pane" })).toBeInTheDocument();
    expect(screen.getByRole("region", { name: "Tasks pane" })).toBeInTheDocument();
  });

  it("?pane=changes renders only the Changes pane", async () => {
    window.history.replaceState(null, "", "/?pane=changes&session=csv");
    try {
      render(<App client={makeClient()} />);
      expect(await screen.findByRole("region", { name: "Changes pane" })).toBeInTheDocument();
      expect(screen.queryByRole("navigation", { name: "Panes" })).toBeNull();
      expect(screen.queryByLabelText("Find a session")).toBeNull();
    } finally {
      window.history.replaceState(null, "", "/");
    }
  });
});

describe("changes pane", () => {
  async function openChanges() {
    await openSession("csv");
    fireEvent.click(tab("Changes"));
    await screen.findByRole("region", { name: "Diff of csvio/tokenizer.py" });
  }

  it("revert hunk calls changes.hunk with action revert and marks it", async () => {
    await openChanges();
    const hunk = spyOnCall("changes.hunk");
    fireEvent.click(screen.getByRole("button", { name: "Revert hunk" }));
    await waitFor(() => expect(hunk).toHaveBeenCalledWith({ sessionId: "csv", path: "csvio/tokenizer.py", hunkId: "h1", action: "revert" }));
    expect(await screen.findByText("reverted")).toBeInTheDocument();
  });

  it("push needs confirm", async () => {
    await openChanges();
    const push = spyOnCall("changes.push");
    fireEvent.click(screen.getByRole("button", { name: /^Push/ }));
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }));
    await new Promise(r => setTimeout(r, 50));
    expect(push).not.toHaveBeenCalled();
    expect(screen.queryByRole("dialog")).toBeNull();
  });

  it("PR confirm starts from the draft setting and sends the flag", async () => {
    await openChanges();
    const pr = spyOnCall("changes.pr");
    fireEvent.click(screen.getByRole("button", { name: /Open PR/ }));
    const dlg = screen.getByRole("dialog");
    expect(within(dlg).getByRole("switch", { name: "Draft" })).toBeChecked();
    fireEvent.click(within(dlg).getByRole("button", { name: "Open PR" }));
    await waitFor(() => expect(pr).toHaveBeenCalledWith({ sessionId: "csv", draft: true }));
    expect(await screen.findByText(/CI pending/i)).toBeInTheDocument();
  });
});

describe("tasks pane", () => {
  it("task tail keeps the last 200 lines", async () => {
    await openSession("csv");
    fireEvent.click(tab("Tasks"));
    await screen.findByText("Watching tests/io");
    const base: BgTask = { id: "watch", sessionId: "csv", title: "Watching tests/io", kind: "watcher", status: "running", keepAwake: false, detail: "", tail: [] };
    const lines: string[] = [];
    act(() => {
      for (let i = 0; i < 500; i++) {
        lines.push(`line ${i}`);
        applyEvent({ type: "task", task: { ...base, tail: [...lines] } });
      }
    });
    fireEvent.click(screen.getByRole("button", { name: "Show output of Watching tests/io" }));
    const term = screen.getByRole("log", { name: "Output of Watching tests/io" });
    const shown = term.querySelectorAll("div");
    expect(shown).toHaveLength(200);
    expect(shown[0].textContent).toBe("line 300");
    expect(shown[199].textContent).toBe("line 499");
  });

  it("the keep-awake switch is the Bridge setting and works with nothing running", async () => {
    await openSession("csv");
    fireEvent.click(tab("Tasks"));
    const sw = await screen.findByRole("switch", { name: "Keep awake" });
    expect(sw).toBeEnabled();
    await waitFor(() => expect(sw).toBeChecked());
    fireEvent.click(sw);
    await waitFor(() => expect(useSettings.getState().values["bridge.keepAwake"]).toBe(false));
    expect(screen.getByText(/the PC may sleep mid-task/)).toBeInTheDocument();
  });

  it("a session waiting on Nate shows with Answer, which opens it", async () => {
    await openSession("csv");
    fireEvent.click(tab("Tasks"));
    const row = (await screen.findByText("Upgrade httpx to 0.28", { selector: "[data-waiting] span" })).closest("[data-waiting]") as HTMLElement;
    expect(screen.getByText(/1 waiting on you/)).toBeInTheDocument();
    fireEvent.click(within(row).getByRole("button", { name: "Answer" }));
    await waitFor(() => expect(useUi.getState().route).toEqual({ view: "session", id: "httpx" }));
  });
});

describe("side chat", () => {
  it("side chat never calls session.send", async () => {
    await openSession("csv");
    const send = spyOnCall("session.send");
    fireEvent.click(tab("Side chat"));
    const box = await screen.findByRole("textbox", { name: "Side chat" });
    fireEvent.change(box, { target: { value: "how long will it take?" } });
    fireEvent.keyDown(box, { key: "Enter" });
    expect(await screen.findByText("how long will it take?")).toBeInTheDocument();
    const toSession = spyOnCall("sidechat.toSession");
    fireEvent.click(screen.getAllByRole("button", { name: /Add to mission/ })[0]);
    await waitFor(() => expect(toSession).toHaveBeenCalled());
    expect(send).not.toHaveBeenCalled();
    expect(useUi.getState().route).toEqual({ view: "session", id: "csv" });
  });
});
