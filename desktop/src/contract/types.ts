// The UI-backend contract: the only data shapes the UI knows. The mock backend
// implements it now; `python -m Alpha_Code serve` implements it later.

export type SessionStatus = "running" | "waiting" | "review" | "done" | "failed" | "idle";
export type PermissionMode = "plan" | "default" | "accept-edits" | "bypass";
export type PermissionChoice = "once" | "always" | "deny";

export interface CortexRef {
  id: string; label: string; where: "local" | "remote" | "frontier";
  fitsGpu?: boolean; costPerMTok?: number; sizeGb?: number; available?: boolean;
  detail?: string; contextK?: number; tokPerSec?: number; record?: string; note?: string;
}

export interface SessionSummary {
  id: string; title: string; project: string; status: SessionStatus;
  pinned: boolean; archived: boolean; updatedAt: string; elapsed: string;
  group: "Today" | "This week" | "Older"; detail?: string;
}

export interface Proposal { id: string; title: string; why: string; project: string }

export interface Criterion { id: string; label: string; command: string; last: "pass" | "fail" | "unknown" }

export interface Mission {
  objective: string;
  criteria: Criterion[];
  plan: { steps: string[]; current: number };
  now: string;
  step: number; maxSteps: number;
  costUsd: number; minutes: number; maxMinutes: number;
  cortex: CortexRef;
  counts: { decisions: number; constraints: number; specialists: number };
}

export type RecordKind = "constraint" | "decision" | "failure" | "procedure" | "investigation";
export type RecordStatus = "reliable" | "outdated" | "contradicted" | "unverified" | "confirmed";
export interface RecordEntry {
  id: string; kind: RecordKind; text: string; by: string; step: number; status: RecordStatus; pinned?: boolean;
}

export type Turn =
  | { kind: "user"; id: string; text: string }
  | { kind: "alpha"; id: string; step: number; text: string }
  | { kind: "tool"; id: string; step: number; tool: string; target: string; ms: number; expected: string; got: string; surprise: boolean; replanned?: string }
  | { kind: "decision"; id: string; entry: RecordEntry }
  | { kind: "ask"; id: string; askId: string; step: number; title: string; reason: string; command: string; why: string; always: string; answered?: PermissionChoice }
  | { kind: "learned"; id: string; step: number; entry: RecordEntry; from: string };

export interface Session {
  summary: SessionSummary; mission: Mission; turns: Turn[]; mode: PermissionMode;
  branch: string; worktree: string; record: RecordEntry[];
  /** The page Alpha is using in the built-in browser, and what it is reading there. */
  browsing?: { url: string; reading: string };
}

export interface DiffLine { t: " " | "+" | "-"; s: string }
export interface Hunk { id: string; header: string; lines: DiffLine[]; state: "pending" | "accepted" | "reverted" }
/** One command Alpha ran, as the Terminal pane shows it. */
export interface TermEntry { id: string; command: string; cwd: string; output: string; status: "running" | "ok" | "failed"; at: string }
/** Settings-free view of this computer (system.info), for the Bridge. */
export interface SystemInfo {
  host: string; os: string; uptimeS: number | null; lanIp: string; at: number;
  cpu: { name: string; cores: number; percent: number | null };
  memory: { totalMb?: number; usedMb?: number; commitMb?: number; commitLimitMb?: number };
  gpus: { name: string; vramMb: number; usedMb: number; util: number | null; tempC: number | null; watts: number | null; driver: string;
    apps: { pid: number; name: string; memMb: number }[] }[];
  disks: { mount: string; totalMb: number; freeMb: number }[];
  power: { pluggedIn: boolean; percent: number | null; minutesLeft: number | null; saver: boolean } | null;
  processes: { name: string; memMb: number; count: number }[];
  alphaMb: number | null;
  toolchain: { name: string; version: string; path: string }[];
  cortexes: { id: string; label: string; url: string; up: boolean }[];
  alpha: { home: string; homeMb: number; sessions: number; running: number; memories: number; lessons: number; remote: boolean };
}
/** Alpha's own mind (alpha.mind): feeling, memory size, the last cognitive cycles, the last sleep. */
export interface MindCycle { at: number; objective: string; action: string; outcome: string; surprise: number; rpe: number; feeling: string | null }
export interface SleepReport { at: number; slept: boolean; pruned: number; merged: number;
  before: { entities: number; relations: number; observations: number }; after: { entities: number; relations: number; observations: number } }
export interface MindState {
  ready: boolean; loading: boolean; error: string; feeling?: string | null; valence?: number | null; arousal?: number | null; mood?: number | null;
  concepts?: number; links?: number; memories?: number; bySource?: Record<string, number>; avgSurprise?: number | null;
  goal?: string | null; nextAction?: string | null; cycles: MindCycle[]; lastSleep: SleepReport | null; sleepOn: boolean; sleepAt: string;
}
/** One project Alpha has worked in (projects.overview), for This PC. */
export interface ProjectInfo {
  path: string; name: string; sessions: number; running: number; waiting: number; lastActive: number;
  branch?: string; dirty?: number; lastCommit?: string; missing?: boolean;
  worktrees: { sessionId: string; path: string; exists: boolean; stale: boolean; title: string }[];
}
export interface FileChange { path: string; status: "M" | "A" | "D"; add: number; del: number; hunks: Hunk[] }
export type PrState = { url?: string; ci?: "pending" | "pass" | "fail"; draft: boolean } | null;

export interface BgTask {
  id: string; sessionId: string; title: string; kind: "server" | "tests" | "watcher" | "subagent" | "download" | "scheduled";
  status: "running" | "done" | "failed" | "stopped" | "scheduled"; keepAwake: boolean; tail: string[]; detail: string; when?: string;
}

export type AgentState = "running" | "blocked" | "waiting" | "done" | "failed" | "resting";
export interface Agent {
  id: string; role: string; cortex: string; objective: string; step: number; maxSteps: number;
  track: [number, number]; state: AgentState; spawnedBy?: string; tools: string[]; keeps?: string; jobs?: number;
}
export type SharedEntry = RecordEntry & { writtenBy: string; readBy: string[] };
export interface AgentGraph { agents: Agent[]; entries: SharedEntry[] }

export type ForgeStage = "proposed" | "tested" | "judged" | "registered" | "in-use" | "retired";
export interface ToolNode {
  id: string; name: string; kind: "builtin" | "forged" | "plugin" | "trial"; version?: string; perms: string;
  uses: number; asPredicted: number | null; tests?: [number, number]; stage: ForgeStage;
  history: { version: string; date: string; note: string }[]; createdBy?: string; helped: string[]; note?: string;
  /** The family it belongs to (files, git, tests, web...), or the MCP server's name. */
  group?: string; core?: boolean;
}

export type MemKind = "person" | "fact" | "decision" | "procedure" | "project" | "episode";
export type MemSource = "lived" | "told" | "read" | "inferred";
export interface MemNode {
  id: string; label: string; kind: MemKind; source: MemSource; strength: number; stale: boolean;
  project?: string; born: string; changedBySleep?: boolean; contradicted?: boolean;
  recalledAtStep?: number; decay?: string; history?: { when: string; text: string }[];
}
export interface MemEdge { a: string; b: string }
export interface MemGraph { nodes: MemNode[]; edges: MemEdge[]; asOf: string }
export interface WhyStep { text: string; source: MemSource; where: string; when: string }

export interface Download {
  id: string; name: string; source: string; why: string; sizeBytes: number; doneBytes: number;
  state: "asked" | "running" | "done" | "failed" | "cancelled"; sessionId?: string; url?: string;
}

export type SettingValue = boolean | string | number | string[];
export type Settings = Record<string, SettingValue>;
export interface Connector {
  id: string; name: string; kind: "mcp" | "plugin" | "skill" | "connector"; enabled: boolean;
  tools: string[]; perms: string; note?: string;
}
export interface Identity { name: string; persona: string; values: string[] }
export interface SideMessage { role: "user" | "alpha"; text: string; from?: string }

/** Alpha's model runner (the bundled llama-server). */
export type GpuLayers = string;   // "auto", "all" or a number of layers
export interface RunSettings {
  context: number; gpuLayers: GpuLayers; threads: number; batch: number; ubatch: number;
  flashAttn: "auto" | "on" | "off"; cacheK: string; cacheV: string; parallel: number; port: number;
  loadMode: "auto" | "mmap" | "mlock" | "mmap+mlock" | "none"; fit: boolean; temperature: number | null;
  reasoning: "deepseek" | "auto" | "none"; vision: boolean; extra: string;
}
export interface LocalModel {
  path: string; file: string; name: string; folder: string; sizeMb: number; arch: string; params: string; quant: string;
  layers: number; trainedContext: number; experts: number; vision: boolean; own: boolean; kvMbPer1k: number; settings: RunSettings;
}
export interface RunStatus {
  state: "stopped" | "loading" | "running" | "stopping" | "error"; model?: string; name?: string; port?: number; url?: string;
  since?: number; ready?: number; progress?: number; error?: string; pid?: number; settings?: RunSettings; autostart: boolean; last?: string | null;
}
export interface ModelFolder { path: string; builtin: boolean; exists: boolean; own: boolean }
export interface ModelDownload {
  id: string; repo: string; file: string; parts: string[]; dest: string; totalMb: number; doneMb: number;
  state: "running" | "done" | "error" | "cancelled"; error: string; path?: string;
}
export interface ModelsOverview {
  engine: { found: boolean; path: string; version: string; backend: "cuda" | "vulkan" | "cpu" };
  folders: ModelFolder[]; models: LocalModel[]; status: RunStatus; downloads: ModelDownload[];
  gpus: SystemInfo["gpus"]; memory: SystemInfo["memory"];
}
export interface HfRepo { repo: string; downloads: number; likes: number; updated: string }
export interface HfFile { file: string; sizeMb: number; parts: string[]; quant: string; mmproj: boolean }
export interface RunEstimate { weightsMb: number; kvMb: number; totalMb: number }
