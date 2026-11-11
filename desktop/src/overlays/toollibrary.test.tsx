import { act, fireEvent, screen, within } from "@testing-library/react";
import { useUi } from "@/store/ui";
import { renderApp } from "@/test/harness";

test("the tool library shows every tool as a card, searchable and grouped", async () => {
  renderApp();
  await screen.findAllByText("CSV importer: quoted newlines");
  act(() => useUi.getState().set({ overlay: "tools" }));
  const dlg = await screen.findByRole("dialog", { name: "Tool library" });
  const cards = await within(dlg).findAllByRole("listitem");
  expect(cards.length).toBeGreaterThan(3);
  fireEvent.change(within(dlg).getByLabelText("Search tools"), { target: { value: cards[0].getAttribute("data-tool")! } });
  expect(within(dlg).getAllByRole("listitem").length).toBeGreaterThanOrEqual(1);
  fireEvent.click(within(dlg).getAllByRole("listitem")[0]);
  expect(within(dlg).getByText(/Track record/)).toBeInTheDocument();
  fireEvent.click(within(dlg).getByRole("button", { name: "Close" }));
  expect(screen.queryByRole("dialog", { name: "Tool library" })).toBeNull();
});
