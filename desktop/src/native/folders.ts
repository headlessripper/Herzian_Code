// This PC folders: what Herzian Code may read, edit or run in. Rust keeps the list and gates every file command.
import { invoke } from "./tauri";

export type Access = "read" | "edit" | "run";
export interface Folder { path: string; access: Access; pinned: boolean }

export const foldersList = () => invoke<Folder[]>("folders_list");
/** `path` "" opens the system folder picker. Call with "run" only after the person confirmed it. */
export const foldersAdd = (path: string, access: Access) => invoke<Folder[]>("folders_add", { path, access });
export const foldersSetAccess = (path: string, access: Access) => invoke<Folder[]>("folders_set_access", { path, access });
export const foldersRemove = (path: string) => invoke<Folder[]>("folders_remove", { path });
export const foldersPin = (path: string, pinned: boolean) => invoke<Folder[]>("folders_pin", { path, pinned });

/** Pick a project folder with the OS dialog and let Herzian edit in it (a project is where a session works).
 *  The folder's path, or null when the person cancelled. */
export async function addProjectFolder(): Promise<string | null> {
  const { isTauri, pickFolder } = await import("./tauri");
  if (!isTauri()) {                                     // the browser build (npm run dev): no OS dialog, ask for a path
    const p = window.prompt("Folder to work in (full path)")?.trim();
    return p || null;
  }
  const path = await pickFolder();
  if (!path) return null;
  await foldersAdd(path, "edit");
  return path;
}
