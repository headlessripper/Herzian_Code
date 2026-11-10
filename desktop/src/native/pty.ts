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
  const { listen } = await import("@tauri-apps/api/event");
  const id = await invoke<string>("pty_open", { cwd: opts.cwd, shell: opts.shell, cols: opts.cols, rows: opts.rows });
  const data: ((s: string) => void)[] = [];
  const exit: ((c: number) => void)[] = [];
  const offs = await Promise.all([
    listen<{ data: string }>(`pty://${id}`, e => data.forEach(cb => cb(e.payload.data))),
    listen<{ code: number }>(`pty-exit://${id}`, e => exit.forEach(cb => cb(e.payload.code))),
  ]);
  return {
    id,
    write: s => void invoke("pty_write", { id, data: s }).catch(() => {}),
    resize: (cols, rows) => void invoke("pty_resize", { id, cols, rows }).catch(() => {}),
    close: () => { offs.forEach(off => off()); void invoke("pty_close", { id }).catch(() => {}); },
    onData: cb => void data.push(cb),
    onExit: cb => void exit.push(cb),
  };
}
