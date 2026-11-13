// Read-only views of the worktree. Rust refuses anything outside the This PC folders.
import { invoke, isTauri } from "./tauri";

export interface Entry { path: string; name: string; dir: boolean; size: number }
export interface FileView { text: string | null; size: number; binary: boolean; tooLarge: boolean }

export const fsTree = (root: string, depth: number) => invoke<Entry[]>("fs_tree", { root, depth });
export const fsRead = (path: string, max: number) => invoke<FileView>("fs_read", { path, max });
export const fsReveal = (path: string) => invoke<void>("fs_reveal", { path });
/** Save an edited file (Rust allows it only in folders with edit access). Returns the bytes written. */
export const fsWrite = (path: string, text: string) => invoke<number>("fs_write", { path, text });

/** Save Markdown where Nate picks (OS dialog); returns the path, or null when cancelled. Outside the app it downloads. */
export async function saveText(name: string, text: string): Promise<string | null> {
  if (!isTauri()) {
    const a = document.createElement("a");
    a.href = URL.createObjectURL(new Blob([text], { type: "text/markdown" }));
    a.download = name; a.click(); URL.revokeObjectURL(a.href);
    return name;
  }
  return invoke<string | null>("fs_export", { name, text });
}
