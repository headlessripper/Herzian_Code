import { describe, expect, it } from "vitest";
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { openSession, renderApp, spyOnCall } from "@/test/harness";

describe("first run", () => {
  it("asks who you are, prefilled from the account, and shows your initials after", async () => {
    renderApp({ fresh: true });
    const dlg = await screen.findByRole("dialog", { name: "Welcome to Herzian Code" });
    const name = within(dlg).getByLabelText(/Your name/) as HTMLInputElement;
    expect(name.value).toBe("nate");
    fireEvent.change(name, { target: { value: "Ikenna Great" } });
    expect(within(dlg).getByLabelText("Your initials IG")).toBeTruthy();
    const set = spyOnCall("profile.set");
    fireEvent.click(within(dlg).getByRole("button", { name: /Get started/ }));
    await waitFor(() => expect(screen.queryByRole("dialog", { name: "Welcome to Herzian Code" })).toBeNull());
    expect(set).toHaveBeenCalledWith(expect.objectContaining({ onboarded: true, patch: expect.objectContaining({ name: "Ikenna Great", callMe: "Ikenna" }) }));
    expect(screen.getByRole("button", { name: "You: Ikenna Great" }).textContent).toBe("IG");
  });

  it("does not ask again once you are known", async () => {
    renderApp();
    await screen.findByRole("button", { name: "You: Nate" });
    expect(screen.queryByRole("dialog", { name: "Welcome to Herzian Code" })).toBeNull();
  });
});

describe("profile in settings", () => {
  it("the avatar opens Settings > Profile, where your details change", async () => {
    renderApp();
    fireEvent.click(await screen.findByRole("button", { name: "You: Nate" }));
    const dlg = await screen.findByRole("dialog", { name: "Settings" });
    const nav = within(dlg).getByRole("navigation", { name: "Settings sections" });
    expect(within(nav).getByRole("button", { name: /Profile/ }).getAttribute("aria-current")).toBe("page");
    const set = spyOnCall("profile.set");
    const name = await within(dlg).findByLabelText("Your name");
    fireEvent.change(name, { target: { value: "Ikenna Great" } });
    fireEvent.blur(name);
    await waitFor(() => expect(set).toHaveBeenCalledWith({ patch: { name: "Ikenna Great" } }));
  });

  it("can show the welcome screen again", async () => {
    renderApp();
    fireEvent.click(await screen.findByRole("button", { name: "You: Nate" }));
    const dlg = await screen.findByRole("dialog", { name: "Settings" });
    fireEvent.click(await within(dlg).findByRole("button", { name: "Show it" }));
    await screen.findByRole("dialog", { name: "Welcome to Herzian Code" });
  });
});

describe("chat or work", () => {
  it("pinning Chat drops the mission and dock; Work brings them back", async () => {
    await openSession("csv");
    const set = spyOnCall("session.setStyle");
    const group = screen.getByRole("radiogroup", { name: "Chat or work" });
    fireEvent.click(within(group).getByRole("radio", { name: /Chat/ }));
    await waitFor(() => expect(document.querySelector(".mission")).toBeNull());
    expect(screen.getByRole("main", { name: "Chat" })).toBeTruthy();
    expect(set).toHaveBeenCalledWith({ id: "csv", style: "chat" });
    fireEvent.click(within(group).getByRole("radio", { name: /Work/ }));
    await waitFor(() => expect(document.querySelector(".mission")).not.toBeNull());
  });

  it("offers Auto permissions in the composer", async () => {
    await openSession("csv");
    const set = spyOnCall("session.setMode");
    fireEvent.click(screen.getAllByRole("button", { name: /^Permission mode/ }).at(-1)!);
    fireEvent.click(screen.getByRole("menuitemradio", { name: /^Auto/ }));
    expect(set).toHaveBeenCalledWith({ id: "csv", mode: "auto" });
  });
});
