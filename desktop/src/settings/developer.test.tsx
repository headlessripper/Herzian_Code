// Settings > Developer and Environment: Alpha served to other apps and devices; Alpha's tunables changed from the app.
import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import { renderApp, spyOnCall } from "@/test/harness";
import { useUi } from "@/store/ui";

async function open(tab: "developer" | "environment") {
  renderApp({ speed: 100 });
  await screen.findAllByText("CSV importer: quoted newlines");
  act(() => useUi.getState().set({ settingsTab: tab }));
  return screen.findByRole("dialog", { name: "Settings" });
}

describe("developer server", () => {
  it("starts, shows where to reach Alpha on the network, and exposes the web chat", async () => {
    const dlg = await open("developer");
    const conf = spyOnCall("dev.configure");
    fireEvent.click(await within(dlg).findByRole("switch", { name: "Run the developer server" }));
    await within(dlg).findByRole("status", { name: "Server running" });
    fireEvent.click(within(dlg).getByRole("switch", { name: "Serve on the local network" }));
    expect(await within(dlg).findByText("http://192.168.1.20:7850/v1")).toBeTruthy();
    fireEvent.click(within(dlg).getByRole("switch", { name: "Expose Web UI" }));
    await waitFor(() => expect(conf).toHaveBeenCalledWith({ patch: { webui: true } }));
    expect(await within(dlg).findByRole("link", { name: /Open/ })).toBeTruthy();
    fireEvent.click(within(dlg).getByRole("switch", { name: "Public link with Cloudflare" }));
    expect(await within(dlg).findByText("https://quiet-alpha-mock.trycloudflare.com/v1")).toBeTruthy();
  });

  it("a new API key is shown once, then only its prefix, and can be revoked", async () => {
    const dlg = await open("developer");
    fireEvent.change(await within(dlg).findByLabelText("New key name"), { target: { value: "my phone" } });
    fireEvent.click(within(dlg).getByRole("button", { name: /Create key/ }));
    const shown = await within(dlg).findByRole("status", { name: "New API key" });
    expect(shown.textContent).toMatch(/sk-alpha-mock/);
    fireEvent.click(within(shown).getByRole("button", { name: "Done" }));
    const row = await within(dlg).findByRole("listitem", { name: "Key my phone" });
    expect(row.textContent).not.toMatch(/secret/);
    fireEvent.click(within(row).getByRole("button", { name: "Revoke my phone" }));
    await waitFor(() => expect(within(dlg).queryByRole("listitem", { name: "Key my phone" })).toBeNull());
  });

  it("refuses Herzian Code's own port", async () => {
    const dlg = await open("developer");
    const port = await within(dlg).findByLabelText("Port");
    fireEvent.change(port, { target: { value: "7841" } });
    fireEvent.blur(port);
    expect(await within(dlg).findByRole("alert")).toHaveTextContent(/7841/);
  });
});

describe("environment", () => {
  it("lists Alpha's settings by group, searches, and saves a change for restart", async () => {
    const dlg = await open("environment");
    fireEvent.change(await within(dlg).findByLabelText("Search settings"), { target: { value: "context" } });
    const input = await within(dlg).findByLabelText("ALPHA_AC_RUN_CONTEXT");
    const set = spyOnCall("env.set");
    fireEvent.change(input, { target: { value: "16384" } });
    fireEvent.keyDown(input, { key: "Enter" });
    await waitFor(() => expect(set).toHaveBeenCalledWith({ key: "ALPHA_AC_RUN_CONTEXT", value: "16384" }));
    expect(await within(dlg).findByText("changed by you")).toBeTruthy();
    expect(within(dlg).getByRole("status")).toHaveTextContent(/Restart Alpha to apply/);
    fireEvent.click(within(dlg).getByRole("button", { name: "Reset ALPHA_AC_RUN_CONTEXT" }));
    await waitFor(() => expect(within(dlg).queryByText("changed by you")).toBeNull());
  });

  it("a bad value is refused and a secret is never shown", async () => {
    const dlg = await open("environment");
    fireEvent.change(await within(dlg).findByLabelText("Search settings"), { target: { value: "ALPHA" } });
    const n = await within(dlg).findByLabelText("ALPHA_AC_RUN_CONTEXT");
    fireEvent.change(n, { target: { value: "lots" } });
    fireEvent.blur(n);
    expect(await within(dlg).findByRole("alert")).toHaveTextContent(/needs a int/);
    const key = within(dlg).getByLabelText("ALPHA_LLM_API_KEY") as HTMLInputElement;
    expect(key.type).toBe("password");
    expect(key.value).toBe("");
  });
});
