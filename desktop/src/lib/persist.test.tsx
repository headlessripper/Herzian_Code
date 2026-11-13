// What the person changes stays: tabs, filters, drafts and the page survive leaving and restarting.
import { act, fireEvent, render, screen } from "@testing-library/react";
import { clearPersisted, readPersisted, usePersisted, writePersisted } from "./persist";

function Box({ k }: { k: string }) {
  const [v, setV] = usePersisted(k, "");
  return <input aria-label="box" value={v} onChange={e => setV(e.target.value)} />;
}

beforeEach(() => clearPersisted());

test("a value is saved as it changes and read back by the next mount", () => {
  const first = render(<Box k="draft:s1" />);
  fireEvent.change(screen.getByLabelText("box"), { target: { value: "half a thought" } });
  first.unmount();
  render(<Box k="draft:s1" />);
  expect(screen.getByLabelText("box")).toHaveValue("half a thought");
});

test("each key keeps its own value, and emptying one forgets it", () => {
  writePersisted("draft:a", "A");
  const r = render(<Box k="draft:a" />);
  expect(screen.getByLabelText("box")).toHaveValue("A");
  r.rerender(<Box k="draft:b" />);
  expect(screen.getByLabelText("box")).toHaveValue("");
  fireEvent.change(screen.getByLabelText("box"), { target: { value: "" } });
  expect(readPersisted("draft:b", "gone")).toBe("gone");
});

test("the page the app was on is kept", async () => {
  const { useUi } = await import("@/store/ui");
  act(() => useUi.getState().go({ view: "models", sessionId: "" }));
  expect(readPersisted<{ route: { view: string } }>("ui", { route: { view: "" } }).route.view).toBe("models");
});
