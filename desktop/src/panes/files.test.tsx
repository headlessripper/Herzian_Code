import { fireEvent, screen, waitFor, within } from "@testing-library/react";
import type { Entry, FileView } from "@/native/fs";
import { openSession } from "@/test/harness";

const W = "C:/Users/nateg/.alpha-code/worktrees/csvio/20261110-0412";
const e = (rel: string, dir = false, size = 10): Entry => ({ path: `${W}/${rel}`, name: rel.split("/").pop()!, dir, size });
const TREE: Entry[] = [
  e("csvio", true), e("csvio/tokenizer.py"), e("csvio/reader.py"), e("csvio/__init__.py"),
  e("tests", true), e("tests/io", true), e("tests/io/test_quoted_newlines.py"), e("pyproject.toml"), e("README.md"),
];
const fs = vi.hoisted(() => ({
  fsTree: vi.fn(), fsRead: vi.fn(), fsReveal: vi.fn(),
}));
vi.mock("@/native/fs", () => fs);

beforeEach(() => {
  fs.fsTree.mockResolvedValue(TREE);
  fs.fsRead.mockResolvedValue({ text: "print('hi')\n", size: 12, binary: false, tooLarge: false } satisfies FileView);
  fs.fsReveal.mockResolvedValue(undefined);
});

async function openFiles() {
  await openSession("csv");
  fireEvent.click(within(screen.getByRole("navigation", { name: "Panes" })).getByRole("button", { name: "Files" }));
  await screen.findByRole("button", { name: /^csvio\/tokenizer\.py/ });
}

describe("files pane", () => {
  it("changed files are marked", async () => {
    await openFiles();
    expect(fs.fsTree).toHaveBeenCalledWith(W, 8);
    await waitFor(() => expect(within(screen.getByRole("button", { name: /^csvio\/tokenizer\.py/ })).getByText("M")).toBeInTheDocument());
    expect(within(screen.getByRole("button", { name: /^tests\/io\/test_quoted_newlines\.py/ })).getByText("A")).toBeInTheDocument();
    expect(within(screen.getByRole("button", { name: /^csvio\/reader\.py/ })).queryByText(/^[MAD]$/)).toBeNull();
  });

  it("quick open filters by name", async () => {
    await openFiles();
    const find = screen.getByRole("searchbox", { name: "Find a file" });
    fireEvent.keyDown(window, { key: "p", ctrlKey: true });
    expect(find).toHaveFocus();
    fireEvent.change(find, { target: { value: "tqn" } });
    const hits = within(screen.getByRole("list", { name: "Files" })).getAllByRole("button");
    expect(hits.map(h => h.getAttribute("title"))).toEqual(["tests/io/test_quoted_newlines.py"]);
  });

  it("too large shows Reveal", async () => {
    fs.fsRead.mockResolvedValue({ text: null, size: 5_000_000, binary: false, tooLarge: true } satisfies FileView);
    await openFiles();
    fireEvent.click(screen.getByRole("button", { name: /^README\.md/ }));
    expect(await screen.findByText("Too large to show here")).toBeInTheDocument();
    fireEvent.click(screen.getByRole("button", { name: "Reveal" }));
    await waitFor(() => expect(fs.fsReveal).toHaveBeenCalledWith(`${W}/README.md`));
  });
});
