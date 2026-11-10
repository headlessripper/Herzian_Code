// The shell writes its first output (the prompt, ConPTY's cursor query) the moment it starts. None of it may be lost
// before the terminal attaches: output comes over a Channel made before pty_open, and waits for its reader.
type Msg = { kind: "data"; data: string } | { kind: "exit"; code: number };
const t = vi.hoisted(() => ({ channels: [] as { onmessage: (m: Msg) => void }[], invoke: vi.fn() }));
vi.mock("@tauri-apps/api/core", () => ({
  Channel: class { onmessage: (m: Msg) => void = () => {}; constructor() { t.channels.push(this); } },
}));
vi.mock("./tauri", () => ({ isTauri: () => true, invoke: t.invoke, DesktopOnly: class extends Error {} }));

import { openPty } from "./pty";

test("output that arrives before anyone listens is kept for the terminal", async () => {
  t.invoke.mockImplementation(async (cmd: string, args: { onEvent?: { onmessage: (m: Msg) => void } }) => {
    if (cmd !== "pty_open") return undefined;
    args.onEvent?.onmessage({ kind: "data", data: "\u001b[6n" });
    args.onEvent?.onmessage({ kind: "data", data: "PS C:\code> " });
    return "t1";
  });
  const pty = await openPty({ cwd: "C:/code", shell: "powershell", cols: 80, rows: 24 });
  const got: string[] = [];
  pty.onData(s => got.push(s));
  expect(got.join("")).toBe("\u001b[6nPS C:\code> ");
  const codes: number[] = [];
  pty.onExit(c => codes.push(c));
  t.channels[0].onmessage({ kind: "exit", code: 0 });
  expect(codes).toEqual([0]);
});
