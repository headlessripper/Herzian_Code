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
