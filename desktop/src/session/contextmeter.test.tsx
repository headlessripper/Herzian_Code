import { act, fireEvent, screen, waitFor } from "@testing-library/react";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";
import { renderApp } from "@/test/harness";

test("the composer shows how full the context is and updates on context events", async () => {
  renderApp();
  await waitFor(() => expect(useUi.getState().route).toEqual({ view: "session", id: "csv" }));
  const btn = await screen.findByRole("button", { name: "Context 43% full" });
  fireEvent.click(btn);
  expect(screen.getByRole("dialog", { name: "Context window" })).toHaveTextContent("Auto-compactions1");
  act(() => useSessions.getState().apply({ type: "context", sessionId: "csv", context: { used: 30000, window: 32768, compactions: 2, saved: 40000, spent: 90000 } }));
  expect(screen.getByRole("button", { name: "Context 92% full" })).toBeInTheDocument();
});
