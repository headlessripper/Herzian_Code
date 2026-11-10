// Terminals: a ConPTY per tab in Rust, streamed to xterm.js here.
import { DesktopOnly, invoke, isTauri } from "./tauri";

export type Shell = "powershell" | "gitbash";
export interface PtyHandle {
  id: string;
  write(s: string): void;
  resize(cols: number, rows: number): void;
  close(): void;
  onData(cb: (s: string) => void): void;
  onExit(cb: (code: number) => void): void;
}

/** Opens a shell in `cwd` (Rust refuses folders not allowed to run). Rejects with "desktop app only" in a browser. */
export async function openPty(opts: { cwd: string; shell: Shell; cols: number; rows: number }): Promise<PtyHandle> {
  if (!isTauri()) throw new DesktopOnly();
  const { Channel } = await import("@tauri-apps/api/core");
  // The channel exists before the shell starts, and holds what comes before a reader attaches,
  // so the first prompt and ConPTY's cursor query (which it waits on) are never lost.
  const data: ((s: string) => void)[] = [];
  const exit: ((c: number) => void)[] = [];
  const early: string[] = [];
  let exited: number | null = null, closed = false;
  const ch = new Channel<{ kind: "data"; data: string } | { kind: "exit"; code: number }>();
  ch.onmessage = m => {
    if (closed) return;
    if (m.kind === "data") { if (data.length) data.forEach(cb => cb(m.data)); else early.push(m.data); }
    else { exited = m.code; exit.forEach(cb => cb(m.code)); }
  };
  const id = await invoke<string>("pty_open", { cwd: opts.cwd, shell: opts.shell, cols: opts.cols, rows: opts.rows, onEvent: ch });
  return {
    id,
    write: s => void invoke("pty_write", { id, data: s }).catch(() => {}),
    resize: (cols, rows) => void invoke("pty_resize", { id, cols, rows }).catch(() => {}),
    close: () => { closed = true; void invoke("pty_close", { id }).catch(() => {}); },
    onData: cb => { data.push(cb); for (const s of early.splice(0)) cb(s); },
    onExit: cb => { exit.push(cb); if (exited != null) cb(exited); },
  };
}
