// Attachments: the person gives Alpha files, images and documents to look at, by the button, a paste or a drop.
import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import { useUi } from "@/store/ui";
import { openSession, spyOnCall } from "@/test/harness";

const png = () => new File([new Uint8Array([137, 80, 78, 71])], "shot.png", { type: "image/png" });

test("a chosen file is saved for Alpha, shown as a chip, and goes with the message", async () => {
  await openSession("csv");
  const put = spyOnCall("attachments.put");
  const send = spyOnCall("session.send");
  fireEvent.change(screen.getByLabelText("Choose files to attach"), { target: { files: [new File(["a,b\n1,2"], "data.csv", { type: "text/csv" })] } });
  await waitFor(() => expect(put).toHaveBeenCalledWith({ name: "data.csv", data: expect.stringMatching(/^data:text\/csv;base64,/) }));
  const chips = await screen.findByRole("list", { name: "Attachments" });
  expect(within(chips).getByText("data.csv")).toBeInTheDocument();
  fireEvent.change(screen.getByRole("textbox", { name: "Message Alpha" }), { target: { value: "parse this" } });
  fireEvent.click(screen.getByRole("button", { name: /Send/ }));
  expect(send).toHaveBeenCalledWith({ id: "csv", text: "parse this", attachments: [expect.stringContaining("data.csv")] });
  expect(useUi.getState().attachments).toEqual([]);
  const sent = await screen.findByRole("list", { name: "Attached" });
  expect(within(sent).getByText("data.csv")).toBeInTheDocument();
});

test("a pasted image is attached, with a thumbnail, and can be sent alone", async () => {
  await openSession("csv");
  const send = spyOnCall("session.send");
  const box = screen.getByRole("textbox", { name: "Message Alpha" });
  fireEvent.paste(box, { clipboardData: { files: [png()], types: ["Files"], getData: () => "" } });
  const chips = await screen.findByRole("list", { name: "Attachments" });
  await waitFor(() => expect(chips.querySelector("img.att-thumb")).not.toBeNull());
  fireEvent.click(screen.getByRole("button", { name: /Send/ }));
  expect(send).toHaveBeenCalledWith({ id: "csv", text: "", attachments: [expect.stringContaining("shot.png")] });
});

test("files dropped on the composer are attached, and a chip can be removed", async () => {
  await openSession("csv");
  const composer = document.querySelector(".composer")!;
  fireEvent.drop(composer, { dataTransfer: { files: [png()], types: ["Files"] } });
  const chips = await screen.findByRole("list", { name: "Attachments" });
  fireEvent.click(within(chips).getByRole("button", { name: "Remove shot.png" }));
  await waitFor(() => expect(screen.queryByRole("list", { name: "Attachments" })).toBeNull());
});
