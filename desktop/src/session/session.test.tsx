import { act, fireEvent, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";
import { client, openSession, spyOnCall, transport } from "@/test/harness";

test("mission bar shows objective, criteria and plan", async () => {
  await openSession("csv");
  expect(screen.getByText("Make the CSV importer accept quoted newlines without breaking the public API")).toBeInTheDocument();
  expect(screen.getByText("pytest tests/api").closest(".crit")).toHaveClass("fail");
  expect(screen.getByText("pytest tests/io").closest(".crit")).toHaveClass("pass");
  expect(screen.getByText("plan 4/7")).toBeInTheDocument();
  expect(screen.getByText("step 41/200")).toBeInTheDocument();
  expect(document.querySelectorAll(".steps i.d")).toHaveLength(3);
});

test("surprise card shows expected vs got and replanned", async () => {
  await openSession("csv");
  const card = screen.getByText("2 failed: read_csv() now returns a list, not an iterator").closest(".tool")!;
  expect(card).toHaveClass("surprise");
  expect(within(card as HTMLElement).getByText("Surprise")).toBeInTheDocument();
  expect(within(card as HTMLElement).getByText("Replanned")).toBeInTheDocument();
  expect(within(card as HTMLElement).getByText("keep the iterator; buffer one quoted field inside the tokenizer")).toBeInTheDocument();
});

test("alpha turns group with their tool cards under one step", async () => {
  await openSession("csv");
  const blocks = document.querySelectorAll(".convo .ma");
  expect(blocks).toHaveLength(2);
  expect(blocks[0].querySelector(".who")).toHaveTextContent("step 38");
  expect(blocks[0].querySelectorAll(".tool")).toHaveLength(2);
  expect(blocks[0].querySelector("code")).toHaveTextContent("read_csv()");
});

test("overrule turns a decision into a constraint", async () => {
  const user = userEvent.setup();
  await openSession("csv");
  await user.click(screen.getByRole("button", { name: "Overrule" }));
  await user.type(screen.getByRole("textbox", { name: "Make this a constraint" }), "read_csv() may return a list");
  await user.click(screen.getByRole("button", { name: "Save constraint" }));
  await user.click(screen.getByRole("button", { name: /Mission/ }));
  const drawer = await screen.findByRole("complementary", { name: "Job record" });
  const cons = within(drawer).getByRole("region", { name: "Constraints" });
  await waitFor(() => expect(cons).toHaveTextContent("read_csv() may return a list"));
  expect(cons).toHaveTextContent("Nate");
});

test("pin a decision", async () => {
  const user = userEvent.setup();
  await openSession("csv");
  const spy = spyOnCall("decision.pin");
  await user.click(screen.getByRole("button", { name: "Pin" }));
  expect(spy).toHaveBeenCalledWith({ sessionId: "csv", entryId: "r-dec-38", pinned: true });
  expect(await screen.findByRole("button", { name: "Pinned" })).toBeInTheDocument();
});

test("double click on Allow once sends one answer", async () => {
  const user = userEvent.setup();
  await openSession("csv");
  const spy = spyOnCall("permission.answer");
  await user.dblClick(screen.getByRole("button", { name: "Allow once" }));
  expect(spy).toHaveBeenCalledTimes(1);
  expect(await screen.findByText("Allowed once")).toBeInTheDocument();
});

test("Always allow needs a confirm", async () => {
  const user = userEvent.setup();
  await openSession("csv");
  const spy = spyOnCall("permission.answer");
  await user.click(screen.getByRole("button", { name: "Always allow uv pip" }));
  const dialog = screen.getByRole("dialog");
  expect(dialog).toHaveTextContent("uv pip");
  await user.click(within(dialog).getByRole("button", { name: "Cancel" }));
  expect(spy).not.toHaveBeenCalled();
  await user.click(screen.getByRole("button", { name: "Always allow uv pip" }));
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Always allow" }));
  expect(spy).toHaveBeenCalledWith({ sessionId: "csv", askId: "ask-41", choice: "always" });
});

test("Esc denies the open ask", async () => {
  await openSession("csv");
  const spy = spyOnCall("permission.answer");
  fireEvent.keyDown(window, { key: "Escape" });
  expect(spy).toHaveBeenCalledWith({ sessionId: "csv", askId: "ask-41", choice: "deny" });
});

test("Esc that closes a dialog or leaves a field does not deny the ask", async () => {
  await openSession("csv");
  const spy = spyOnCall("permission.answer");
  act(() => useUi.getState().set({ settingsTab: "code" }));
  await screen.findByRole("dialog", { name: "Settings" });
  fireEvent.keyDown(window, { key: "Escape" });
  fireEvent.keyDown(screen.getByRole("textbox", { name: "Message Alpha" }), { key: "Escape" });
  expect(spy).not.toHaveBeenCalled();
  expect(screen.getByRole("button", { name: "Allow once" })).toBeInTheDocument();
});

test("a message that cannot be sent stays in the box and says why", async () => {
  await openSession("csv");
  const box = screen.getByRole("textbox", { name: "Message Alpha" });
  fireEvent.change(box, { target: { value: "please keep this" } });
  act(() => transport.setState("closed"));
  fireEvent.click(screen.getByRole("button", { name: "Send" }));
  expect(await screen.findByRole("alert")).toHaveTextContent(/not sent/i);
  expect(box).toHaveValue("please keep this");
});

test("after a reconnect, a session opened earlier is fetched again when you return to it", async () => {
  await openSession("csv");
  act(() => useUi.getState().go({ view: "session", id: "httpx" }));
  await waitFor(() => expect(useSessions.getState().open.httpx).toBeDefined());
  act(() => useUi.getState().go({ view: "session", id: "csv" }));
  const spy = spyOnCall("session.get");
  act(() => transport.setState("closed"));
  act(() => transport.setState("open"));
  await waitFor(() => expect(spy).toHaveBeenCalledWith({ id: "csv" }));
  act(() => useUi.getState().go({ view: "session", id: "httpx" }));
  await waitFor(() => expect(spy).toHaveBeenCalledWith({ id: "httpx" }));
});

test("the ask survives a reconnect", async () => {
  await openSession("csv");
  const spy = spyOnCall("session.get");
  act(() => transport.setState("closed"));
  act(() => transport.setState("open"));
  await waitFor(() => expect(spy).toHaveBeenCalledWith({ id: "csv" }));
  expect(screen.getByRole("button", { name: "Allow once" })).toBeInTheDocument();
});

test("fork from a turn opens the new session", async () => {
  const user = userEvent.setup();
  await openSession("csv");
  const spy = spyOnCall("session.fork");
  const userTurn = screen.getByText(/Quoted fields with newlines in them split/).closest(".turn")!;
  await user.click(within(userTurn as HTMLElement).getByRole("button", { name: "Fork from here" }));
  expect(spy).toHaveBeenCalledWith({ id: "csv", fromTurnId: "t1" });
  await waitFor(() => expect(useUi.getState().route).toMatchObject({ view: "session" }));
  await waitFor(() => expect((useUi.getState().route as { id: string }).id).not.toBe("csv"));
});

test("Enter sends, Shift+Enter is a newline", async () => {
  const user = userEvent.setup();
  await openSession("csv");
  const spy = spyOnCall("session.send");
  const box = screen.getByRole("textbox", { name: "Message Alpha" });
  await user.type(box, "first{Shift>}{Enter}{/Shift}second");
  expect(spy).not.toHaveBeenCalled();
  await user.keyboard("{Enter}");
  expect(spy).toHaveBeenCalledTimes(1);
  expect(spy).toHaveBeenCalledWith({ id: "csv", text: "first\nsecond", attachments: [] });
  expect(box).toHaveValue("");
});

test("mode chips set the permission mode", async () => {
  const user = userEvent.setup();
  await openSession("csv");
  const spy = spyOnCall("session.setMode");
  await user.click(screen.getByRole("button", { name: "Plan" }));
  expect(spy).toHaveBeenCalledWith({ id: "csv", mode: "plan" });
  expect(useSessions.getState().open.csv.mode).toBe("plan");
});

test("done stage shows learned card and put-on-the-ground asks first", async () => {
  const user = userEvent.setup();
  await openSession("csv", { stage: "done" });
  expect(screen.getByText("run tests/io first: 9 s, and it catches tokenizer breaks")).toBeInTheDocument();
  const spy = spyOnCall("changes.land");
  await user.click(screen.getAllByRole("button", { name: "Put on the ground" })[0]);
  await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Cancel" }));
  expect(spy).not.toHaveBeenCalled();
  expect(client).toBeDefined();
});
