// The UI-backend contract: the only data shapes the UI knows. The mock backend
// implements it now; `python -m herzian serve` implements it later.

export type SessionStatus = "running" | "waiting" | "review" | "done" | "failed" | "idle";
export type PermissionMode = "plan" | "default" | "accept-edits" | "auto" | "bypass";
export type PermissionChoice = "once" | "always" | "deny";

export interface CortexRef {
  id: string; label: string; where: "local" | "remote" | "frontier";
  fitsGpu?: boolean; costPerMTok?: number; sizeGb?: number; available?: boolean;
  detail?: string; contextK?: number; tokPerSec?: number; record?: string; note?: string;
  /** How to set it up: the provider, its model, the steps, where to get a key. */
  provider?: string; model?: string; setup?: string[]; keyUrl?: string; keyHint?: string; suggest?: string[];
  action?: string; hasKey?: boolean; needsKey?: boolean; url?: string;
}
export interface ProviderModel { id: string; label: string; contextK?: number | null; costPerMTok?: number; tools?: boolean }

export interface SessionSummary {
  id: string; title: string; project: string; status: SessionStatus;
  pinned: boolean; archived: boolean; updatedAt: string; elapsed: string;
  group: "Today" | "This week" | "Older"; detail?: string;
  /** Started without a folder: it works in a scratch folder of its own until one is picked (session.setProject). */
  scratch?: boolean;
}

export interface Proposal { id: string; title: string; why: string; project: string }

export interface Criterion { id: string; label: string; command: string; last: "pass" | "fail" | "unknown" }

export type SessionStyle = "auto" | "chat" | "work";
/** How the router read the last message: chat | investigate | plan talk; execute starts a job. */
export interface RouteInfo { mode: "chat" | "investigate" | "plan" | "execute"; confidence: number; source: string; reason: string }
export interface Mission {
  objective: string;
  route?: RouteInfo | Record<string, never>;
  criteria: Criterion[];
  plan: { steps: string[]; current: number };
  now: string;
  step: number; maxSteps: number;
  costUsd: number; minutes: number; maxMinutes: number;
  cortex: CortexRef;
  counts: { decisions: number; constraints: number; specialists: number };
  /** The intelligence runtime's state for this job (herzian/server/session.py mission()). */
  runtime?: MissionRuntime;
  /** Measured spend of the current run (herzian/server/session.py telemetry()). */
  telemetry?: {
    promptTokens: number; completionTokens: number; modelCalls: number; toolCalls: number; toolErrors: number;
    specialistCalls: number; agents: number; tokensAllRuns: number; costUsd: number;
  };
}

export interface MissionRuntime {
  phase?: "understand" | "plan" | "act" | "verify" | "complete" | "";
  progress?: { version: number; stale: number; warnings: number; repeats: number; semantic: number; steps: number };
  memory?: { recalls: number; hits: number; writes: number; ms: number };
  skills?: { active: string[]; used: string[]; enforced: string[] };
  context?: { window: number; compactions: number; forced: number };
  artifacts?: { id: string; name: string; chars: number; parts: number }[];
  specialists?: { live: SpecialistJob[]; slots?: Record<string, { busy: number; slots: number }> };
}

export type RecordKind = "constraint" | "decision" | "failure" | "procedure" | "investigation";
export type RecordStatus = "reliable" | "outdated" | "contradicted" | "unverified" | "confirmed";
export interface RecordEntry {
  id: string; kind: RecordKind; text: string; by: string; step: number; status: RecordStatus; pinned?: boolean;
}

export type Turn =
  | { kind: "user"; id: string; text: string; attachments?: string[] }
  | { kind: "alpha"; id: string; step: number; text: string; thinking?: string }
  | { kind: "tool"; id: string; step: number; tool: string; target: string; ms: number; expected: string; got: string; surprise: boolean; replanned?: string }
  | { kind: "decision"; id: string; entry: RecordEntry }
  | { kind: "ask"; id: string; askId: string; step: number; title: string; reason: string; command: string; why: string; always: string; answered?: PermissionChoice }
  | { kind: "learned"; id: string; step: number; entry: RecordEntry; from: string };

export interface Session {
  summary: SessionSummary; mission: Mission; turns: Turn[]; mode: PermissionMode;
  /** Chat, Work, or Auto (the router reads each message). `worked`: a job has run in this session. */
  style?: SessionStyle; worked?: boolean;
  branch: string; worktree: string; record: RecordEntry[];
  /** The page Alpha is using in the built-in browser, and what it is reading there. */
  browsing?: { url: string; reading: string };
  /** How full the cortex's context window is, and what Alpha has done to keep it from filling. */
  context?: ContextState;
}
export interface ContextState { used: number; window: number; compactions: number; saved: number; spent: number }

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
  id: string; sessionId: string; title: string; kind: "session" | "server" | "tests" | "watcher" | "subagent" | "download" | "scheduled";
  status: "running" | "waiting" | "done" | "failed" | "stopped" | "scheduled"; keepAwake: boolean; tail: string[]; detail: string; when?: string;
}

export type AgentState = "running" | "blocked" | "waiting" | "done" | "failed" | "resting";
export interface Agent {
  id: string; role: string; cortex: string; objective: string; step: number; maxSteps: number;
  track: [number, number]; state: AgentState; spawnedBy?: string; tools: string[]; keeps?: string; jobs?: number;
  /** alpha, a live run, or a profile that can be deployed (preset, the person's own, or from a plugin). */
  kind?: "alpha" | "run" | "preset" | "custom" | "plugin"; result?: string; log?: string[]; profile?: string;
  /** Task graph (live runs): run ids it waits for, the check of its change, how the change came back, re-runs after a conflict. */
  after?: string[]; verified?: string; merge?: string; redo?: number;
  /** A profile's record: [done, total] jobs. */
  record?: [number, number];
  /** Live runs: what it owes, what it reported, how it really ended (done | partial | failed ...) and why. */
  contract?: { objective: string; deliverable: "change" | "report"; doneWhen: string[]; maxSteps: number };
  report?: { result?: string; changed?: string; evidence?: string; left?: string };
  task?: string; why?: string; tokens?: number;
}
export interface AgentProfileDef { id?: string; role: string; description: string; tools: string[]; maxSteps?: number; cortex?: string; prompt?: string; kind?: string }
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

export type ToolBoardState = "installed" | "connected" | "available" | "exposed" | "executing";
export interface ToolBoardRow {
  id: string; name: string; kind: ToolNode["kind"]; group: string; state: ToolBoardState;
  installed: boolean; connected: boolean; authorized: boolean; available: boolean; exposed: boolean; executing: number;
}

export type SpecialistState = "queued" | "loading" | "running" | "waiting_for_resources" | "completed" | "failed" | "cancelled";
export interface SpecialistJob {
  id: string; role: string; mandatory: boolean; state: SpecialistState; backend: string; error: string;
  queued_at: number; started_at: number; ended_at: number; waited_s: number; tries: number;
}
export interface SpecialistMonitor {
  live: SpecialistJob[]; recent: SpecialistJob[];
  byRole: Record<string, { completed: number; failed: number; cancelled: number; lastError: string }>;
  errors: Record<string, string>;
  slots?: Record<string, { busy: number; slots: number }>;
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
  state: "asked" | "running" | "paused" | "done" | "failed" | "cancelled"; sessionId?: string; url?: string;
  /** "model" for a Hugging Face model the runner brings home (paused, resumed and cancelled through models.*). */
  kind?: "model" | "file";
  speedMbS?: number; etaS?: number | null;
  /** What is happening now, e.g. "Connection dropped; picking up from 409 MB (try 2)". */
  note?: string; error?: string; verifying?: boolean; path?: string;
}

/** A file the person attached for Alpha to look at. */
export interface AttachmentInfo {
  path: string; name: string; kind: "image" | "pdf" | "document" | "text" | "folder" | "file" | "missing"; size: number;
  /** A small data-URL thumbnail, for images. */
  thumb?: string;
}

export type SettingValue = boolean | string | number | string[];
export type Settings = Record<string, SettingValue>;
export interface Connector {
  id: string; name: string; kind: "mcp" | "plugin" | "skill" | "connector"; enabled: boolean;
  tools: string[]; perms: string; note?: string;
  /** How it is started (a command line or a URL) and the plugin that brought it, if any. */
  command?: string; plugin?: string;
}
export interface PluginView {
  id: string; name: string; description: string; installed: boolean; enabled?: boolean; version?: string; source?: string;
  license?: string; skills: string[]; commands?: string[]; agents?: string[]; servers: string[];
}
export interface MarketPlugin { name: string; description: string; source: string; version?: string; category?: string }
export interface SkillInfo { name: string; description: string; plugin: string; kind: string }
export interface Identity { name: string; persona: string; values: string[] }
/** The person using this copy of Herzian Code (kept on this computer). Until they set a name, it is the OS account's. */
export interface Profile {
  name: string; callMe: string; email: string; role: string; color: string;
  initials: string; systemName: string; onboarded: boolean;
}
export type ProfilePatch = Partial<Pick<Profile, "name" | "callMe" | "email" | "role" | "color">>;
export interface SideMessage { role: "user" | "alpha"; text: string; from?: string }

/** Alpha's model runner (the bundled llama-server). */
export type GpuLayers = string;   // "auto", "all" or a number of layers
export interface RunSettings {
  context: number; gpuLayers: GpuLayers; threads: number; batch: number; ubatch: number;
  flashAttn: "auto" | "on" | "off"; cacheK: string; cacheV: string; parallel: number; port: number;
  loadMode: "auto" | "mmap" | "mlock" | "mmap+mlock" | "none"; fit: boolean; temperature: number | null;
  reasoning: "model" | "deepseek" | "auto" | "none"; vision: boolean; extra: string;
  /** Chat template: auto (Herzian picks and checks it), embedded (the file's own), a llama.cpp built-in name, or a .jinja path. */
  template?: string;
  /** Sampling (null: the model's default), MoE layers kept on the CPU, KV cache on the GPU, and RoPE context stretch. */
  topK?: number | null; topP?: number | null; minP?: number | null; repeatPenalty?: number | null; seed?: number | null;
  cpuMoe?: number; kvOffload?: boolean; ropeScale?: number | null;
}
export interface LocalModel {
  path: string; file: string; name: string; folder: string; sizeMb: number; arch: string; params: string; quant: string;
  layers: number; trainedContext: number; experts: number; vision: boolean; own: boolean; kvMbPer1k: number; settings: RunSettings;
  /** Its image encoder (mmproj), or that it is a vision model whose encoder is not on this computer. */
  mmproj?: string; visionMissing?: boolean;
}
export interface RunStatus {
  state: "stopped" | "loading" | "running" | "stopping" | "error"; model?: string; name?: string; port?: number; url?: string;
  since?: number; ready?: number; progress?: number; error?: string; pid?: number; settings?: RunSettings; autostart: boolean; last?: string | null;
  /** The chat-template plan the model runs with, which attempt it is, and how its check went. */
  template?: TemplatePlan | null; templateTry?: number;
  templateCheck?: { ok: boolean | null; chat?: boolean | null; tool?: boolean | null; leak?: string; error?: string } | null;
  /** The running model's image encoder and whether it passed the image check (null: not checked yet). */
  mmproj?: string; vision?: boolean | null; visionCheck?: string;
  /** The llama.cpp engine the model runs on. */
  engine?: EngineKind | ""; enginePath?: string;
}
export interface TemplatePlan {
  family: string; source: "embedded" | "builtin" | "file"; template: string; tool_mode: "native" | "prompted";
  reasoning: string; kwargs: Record<string, unknown>; reason: string;
}
export interface ModelTemplateInfo {
  fingerprint: { family: string; tools: boolean; thinking: boolean; system: boolean; has_template: boolean; source: string };
  plans: TemplatePlan[]; book: Record<string, unknown>; templateChars: number;
}
export interface ModelFolder { path: string; builtin: boolean; exists: boolean; own: boolean }
export interface ModelDownload {
  id: string; repo: string; file: string; parts: string[]; dest: string; totalMb: number; doneMb: number;
  state: "running" | "paused" | "verifying" | "done" | "error" | "cancelled"; error: string; path?: string;
  /** MB per second while running, and seconds left (null while unknown). */
  speedMbS?: number; etaS?: number | null;
}
/** The backend's own version and its self-update (herzian/server/selfupdate.py). */
export interface BackendUpdateStatus {
  version: string; mode: "packaged" | "git" | "source"; repo: string; latest: string; notes: string; available: boolean;
  checked: number; error: string; staged: string; restartNeeded: boolean;
  progress: { state: "idle" | "checking" | "downloading" | "installing" | "ready" | "error"; file?: string; doneMb?: number; totalMb?: number; error?: string; version?: string; note?: string };
  /** updates.auto; a session is running (an automatic switch waits for it); backend versions on disk; the one to go back to. */
  auto?: boolean; busy?: boolean; installed?: string[]; previous?: string;
  /** The newest app installer published, and its download into <data>/updates/. */
  app?: { latest: string; file: string; sizeMb: number;
    progress: { state: "idle" | "downloading" | "ready" | "error"; doneMb?: number; totalMb?: number; path?: string; version?: string; error?: string } };
}
/** Capability Intelligence (herzian/instruments/capabilities.py): one capability and its live state. */
export interface CapabilityRow {
  id: string; name: string; description: string; provider: string; category: string;
  kind: "tool" | "specialist" | "agent" | "skill" | "provider"; tool: string;
  state: "exposed" | "available" | "held back" | "disabled" | "disconnected" | "not installed" | "loading" | "failed";
  reason: string; permission: string;
}
export interface CapabilityList {
  counts: { exposed: number; available: number; heldBack: number; registered: number; specialists: number; agents: number; skills: number; plugins: number; providers: number; unavailable: number };
  items: CapabilityRow[];
}
export type EngineKind = "cuda" | "cpu" | "vulkan" | "rocm";
/** One llama.cpp engine: installed or offered for this computer, and whether a newer build is out. */
export interface EngineRow {
  kind: EngineKind; label: string; installed: boolean; path: string; version: string; build: number | null;
  latest: string; latestBuild: number | null; updateAvailable: boolean;
  /** Installed by default here; the one the automatic choice runs now; the one the loaded model runs on. */
  default: boolean; active: boolean; running: boolean; failedAt?: number;
}
export interface ModelsOverview {
  engine: {
    found: boolean; path: string; version: string; backend: EngineKind;
    engines?: EngineRow[]; pref?: EngineKind | "auto"; hardware?: string; checked?: number; checkError?: string; updateAvailable?: boolean;
    /** llama.cpp build number, the oldest Herzian runs without warning, and an engine update in progress. */
    build?: number | null; minBuild?: number; old?: boolean;
    update?: { state: "idle" | "checking" | "downloading" | "unpacking" | "done" | "error"; kind?: EngineKind; file?: string; doneMb?: number; totalMb?: number; error?: string; path?: string; version?: string; already?: boolean };
  };
  folders: ModelFolder[]; models: LocalModel[]; status: RunStatus; downloads: ModelDownload[];
  gpus: SystemInfo["gpus"]; memory: SystemInfo["memory"];
}
export interface HfRepo {
  repo: string; downloads: number; likes: number; updated: string;
  task?: string; vision?: boolean; gated?: boolean; params?: string;
}
export interface HfFile {
  file: string; sizeMb: number; parts: string[]; quant: string; mmproj: boolean;
  /** The quant that best fits this computer's GPU; already on this computer. */
  best?: boolean; local?: boolean;
}
export type HfSort = "trending" | "downloads" | "likes" | "newest";
export interface HfCard {
  repo: string; author: string; license: string; gated: boolean; downloads: number; likes: number; updated: string;
  task: string; tags: string[]; arch: string; context: number; paramsB: number | null; base: string; readme: string; url: string;
}
export interface RunEstimate { weightsMb: number; kvMb: number; totalMb: number }

/** One of Alpha's tunables (Settings > Environment). `value` is "" for secrets; `set` says whether one is stored. */
export interface EnvItem {
  key: string; doc: string; group: string; module: string; type: "bool" | "int" | "float" | "list" | "str";
  default: string; value: string; source: "you" | "environment" | "this machine" | ".env" | "default"; secret: boolean; set: boolean | null;
}

/** The developer server (Settings > Developer): Alpha's OpenAI-compatible API and web chat. */
export interface DevConfig {
  enabled: boolean; lan: boolean; port: number; requireKey: boolean; webui: boolean; domain: string; cors: string; remember: boolean; rate: number;
}
export interface DevKey { id: string; name: string; prefix: string; created: number; lastUsed: number | null; requests: number; tokens: number }
export interface DevStatus {
  running: boolean; error: string; since: number | null; config: DevConfig; local: string; lan: string[]; domain: string;
  tunnel: string; tunnelError: string; tunnelAvailable: boolean; passcode: boolean; keys: DevKey[]; model: string; requests: number;
}
export interface DevRequest { at: number; ip: string; who: string; method: string; path: string; model: string; status: number; ms: number; tokens: number }

/** Model orchestration: a request is classified, served by the backend best at what it needs, then judged. */
export interface RouteVerdict { quality: number; confidence: number; cost: number; suitability: number; notes: string }
export interface RouteRequest {
  text?: string; purpose?: string; diff?: string; schema?: Record<string, unknown>; texts?: string[];
  image?: string; question?: string; context?: string; instruction?: string;
}
export interface RouteResult {
  need: { role: string; capability: string; modality: string; difficulty: string; reason: string };
  result: unknown;
  backend: string | null;
  verdict: RouteVerdict | null;
}
export interface RouterRoleStatus {
  order: string[];
  serving: { name: string; can: string[]; where: string; model: string } | null;
  ranked: string[];
  stats: Record<string, { calls: number; fails: number; ms: number; model: string; judged?: number; quality?: number;
    confidence?: number; cost?: number; suitability?: number; last?: RouteVerdict }>;
}
export type RouterStatus = Record<string, RouterRoleStatus | Record<string, unknown>>;

/** A first-run model download, while the backend boots (herzian/models/bundled.py). */
export interface BootProgress { message: string; file: string; done: number; total: number; error: string }
export interface BootStatus { ready: boolean; stage: string; progress?: BootProgress | null }

/** Voice, through OpenVox: one of its built-in voices. */
export interface VoiceInfo { id: string; name: string; accent: string; gender: string }
/** The voice models' first download, as it goes. */
export interface VoiceProgress { file: string; role: string; done: number; total: number }
/** A Windows privacy permission Herzian needs (server winperm.py). */
export interface PermissionItem {
  id: "microphone" | "camera" | "notifications";
  label: string;
  why: string;
  state: "allowed" | "denied" | "off-for-desktop-apps" | "off-for-device" | "unknown";
  detail: string;
  settings: string;
}
export interface PermissionsStatus { platform: string; items: PermissionItem[] }

/** One helper model the GPU broker places (server gpu.py). */
export interface GpuHelper { name: string; device: "gpu" | "cpu"; needMb: number; perMin: number; cpuMs: number; gpuMs: number; moveMs: number; savesMs: number }
/** Where the helper models run, and why they moved. */
export interface GpuStatus {
  gpu: { name?: string; total?: number; free?: number } | null;
  on: boolean;
  forceCpu: boolean;
  budgetMb: number;
  helpers: GpuHelper[];
  moves: { at: number; helper: string; to: string; why: string }[];
}

export interface VoiceStatus {
  /** OpenVox and its engines are in this build. */
  available: boolean; why: string;
  /** The speaking (Kokoro) and listening (faster-whisper) models are downloaded. */
  speak: boolean; hear: boolean;
  preparing: VoiceProgress | null; error: string;
  voices: VoiceInfo[]; default: string; speed: number;
  /** MB still to download before voice works. */
  downloadMb: number;
}
