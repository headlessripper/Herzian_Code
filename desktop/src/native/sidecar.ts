// The backend the desktop app starts for itself (src-tauri/src/sidecar.rs).
import { invoke, isTauri } from "./tauri";

export type SidecarStatus = { managed: boolean; running: boolean; port: number; pid?: number; log?: string; error?: string };

export const sidecarAvailable = () => isTauri();
export const sidecarStatus = () => invoke<SidecarStatus>("sidecar_status");
