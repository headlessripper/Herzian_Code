// The Bridge's view of this computer (src-tauri/src/hw.rs).
import { invoke } from "./tauri";

export interface Cpu { name: string; cores: number; threads: number }
export interface Gpu { name: string; vramMb: number; usedMb: number | null; topProcess: string | null }
export interface Disk { mount: string; freeMb: number }
export interface Hardware { host: string; cpu: Cpu; gpus: Gpu[]; ramMb: number; disks: Disk[] }

/** The last scan, or a fresh one when `rescan`. */
export const bridgeHardware = (rescan = false) => invoke<Hardware>("bridge_hardware", { rescan });

/** Same rule as hw.rs `fits`: the model leaves 20% of the card free for its context. */
export const fits = (vramMb: number, modelGb: number) => modelGb * 1024 * 1.2 <= vramMb;
/** The name Task 14 uses for the same rule. */
export const fitsLocal = fits;
