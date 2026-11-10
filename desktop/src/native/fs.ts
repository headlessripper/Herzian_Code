// Read-only views of the worktree. Rust refuses anything outside the This PC folders.
import { invoke } from "./tauri";

export interface Entry { path: string; name: string; dir: boolean; size: number }
export interface FileView { text: string | null; size: number; binary: boolean; tooLarge: boolean }

export const fsTree = (root: string, depth: number) => invoke<Entry[]>("fs_tree", { root, depth });
export const fsRead = (path: string, max: number) => invoke<FileView>("fs_read", { path, max });
export const fsReveal = (path: string) => invoke<void>("fs_reveal", { path });
