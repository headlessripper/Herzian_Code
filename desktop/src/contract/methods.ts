import type { GpuStatus, PermissionsStatus, AgentGraph, BootStatus, AgentProfileDef, AttachmentInfo, BgTask, Connector, CortexRef, DevConfig, DevKey, DevRequest, DevStatus, Download, EnvItem, FileChange, HfCard, HfFile, HfRepo, HfSort, Identity, Profile, ProfilePatch, MemGraph, MemNode, MindState, ModelDownload, ModelFolder, ModelTemplateInfo, RouteRequest, RouteResult, RouterStatus, MarketPlugin, ModelsOverview, PermissionChoice, PermissionMode, PluginView, PrState, ProviderModel, ProjectInfo, Proposal, RecordEntry, RunEstimate, RunSettings, RunStatus, Session, SessionStyle, SessionSummary, SettingValue, Settings, SideMessage, SkillInfo, SleepReport, SystemInfo, TermEntry, ToolNode, ToolBoardRow, SpecialistMonitor, VoiceStatus, WhyStep, EngineKind, BackendUpdateStatus, CapabilityList } from "./types";

export type Empty = Record<string, never>;

/** Method name -> [params, result]. `serve` must implement exactly these. */
export interface Methods {
  /** Whether Alpha has finished booting (the sidecar answers this, and nothing else, while it loads). */
  "app.status": [Empty, BootStatus];
  "app.updateStatus": [Empty, BackendUpdateStatus];
  "app.updateCheck": [Empty, BackendUpdateStatus];
  "app.update": [Empty, { ok: boolean; started?: boolean; note?: string }];
  "app.updateRollback": [Empty, BackendUpdateStatus];
  "app.downloadUpdate": [Empty, { ok: boolean; started?: boolean }];
  /** Voice (OpenVox): what is ready, its voices; prepare downloads the models once; speak streams voice.audio events. */
  /** The GPU broker: which helper models run on the GPU and why; hint says one will be used soon. */
  "gpu.status": [Empty, GpuStatus];
  /** Windows privacy switches Herzian needs; open shows that switch's page in Windows Settings. */
  "permissions.status": [Empty, PermissionsStatus];
  "permissions.open": [{ id: string }, { ok: boolean; opened: string }];
  "gpu.hint": [{ helper: string; perMinute?: number }, { ok: boolean }];
  "voice.status": [Empty, VoiceStatus];
  "voice.prepare": [Empty, VoiceStatus];
  "voice.speak": [{ text: string; voice?: string; speed?: number; id?: string }, { id: string; chars: number }];
  "voice.stop": [{ id?: string }, { ok: boolean }];
  /** 16-bit mono PCM, base64, at `rate` Hz -> the words. */
  "voice.transcribe": [{ audio: string; rate: number }, { text: string; ms?: number }];
  "session.list": [Empty, { sessions: SessionSummary[]; proposals: Proposal[] }];
  "session.get": [{ id: string }, Session];
  "session.create": [{ objective: string; project: string; cortexId: string; mode: PermissionMode; constraints?: string[]; attachments?: string[] }, { id: string }];
  /** Constraints Alpha remembers for a project; a new session starts with them. */
  "project.constraints": [{ project: string }, string[]];
  "session.fork": [{ id: string; fromTurnId: string }, { id: string }];
  "session.update": [{ id: string; title?: string; pinned?: boolean; archived?: boolean }, SessionSummary];
  "session.delete": [{ id: string }, Empty];
  "session.send": [{ id: string; text: string; attachments: string[] }, Empty];
  "session.pause": [{ id: string }, Empty];
  "session.resume": [{ id: string }, Empty];
  "session.setMode": [{ id: string; mode: PermissionMode }, Empty];
  "session.setProject": [{ id: string; project: string }, SessionSummary];
  "session.setStyle": [{ id: string; style: SessionStyle }, Empty];
  "proposal.accept": [{ id: string }, { sessionId: string }];
  "proposal.dismiss": [{ id: string }, Empty];
  "permission.answer": [{ sessionId: string; askId: string; choice: PermissionChoice }, Empty];
  "decision.pin": [{ sessionId: string; entryId: string; pinned: boolean }, Empty];
  "decision.overrule": [{ sessionId: string; entryId: string; constraint: string }, RecordEntry];
  "cortex.list": [Empty, CortexRef[]];
  /** everywhere: every open session and the default for new ones; else this session (and new ones with newSessionsToo). */
  "cortex.switch": [{ sessionId?: string; cortexId: string; newSessionsToo?: boolean; everywhere?: boolean }, { cortexId: string; sessions: number }];
  /** The models a provider offers, asked of it with the person's key. */
  "cortex.models": [{ provider: string }, { models: ProviderModel[]; error?: string }];
  "cortex.setModel": [{ provider: string; model: string }, CortexRef];
  "cortex.setKey": [{ provider: string; key: string }, CortexRef];
  "cortex.setUrl": [{ provider: string; url: string }, CortexRef];
  "cortex.test": [{ cortexId: string }, { ok: boolean; reply?: string; error?: string }];
  /** Alpha's commands in this session so far (output included), for a Terminal pane opened later. */
  "terminal.history": [{ sessionId: string }, TermEntry[]];
  "changes.list": [{ sessionId: string }, { files: FileChange[]; pr: PrState; repo: string; base: string; git?: boolean }];
  /** Make the session's folder a git repository. */
  "changes.init": [{ sessionId: string }, Empty];
  "changes.hunk": [{ sessionId: string; path: string; hunkId: string; action: "accept" | "revert" }, Empty];
  "changes.commit": [{ sessionId: string; message: string }, { sha: string }];
  "changes.push": [{ sessionId: string }, Empty];
  "changes.pr": [{ sessionId: string; draft: boolean }, { url: string }];
  "changes.land": [{ sessionId: string }, Empty];
  "tasks.list": [{ sessionId?: string }, BgTask[]];
  "tasks.stop": [{ id: string }, Empty];
  "tasks.keepAwake": [{ id: string; on: boolean }, Empty];
  "sidechat.history": [{ sessionId: string }, SideMessage[]];
  "sidechat.send": [{ sessionId: string; text: string }, Empty];
  "sidechat.toSession": [{ sessionId: string; text: string }, Empty];
  "agents.graph": [{ sessionId: string }, AgentGraph];
  "agents.stop": [{ sessionId: string; agentId: string }, Empty];
  "agents.wake": [{ sessionId: string; agentId: string; objective?: string }, { id?: string }];
  /** Send one of the agents to do something now, in the session's folder. */
  "agents.deploy": [{ sessionId: string; agentId: string; objective: string }, { id: string }];
  "agents.list": [Empty, AgentProfileDef[]];
  "agents.save": [{ agent: AgentProfileDef }, AgentProfileDef];
  "agents.delete": [{ id: string }, Empty];
  "tools.list": [Empty, ToolNode[]];
  "tools.review": [{ toolId: string; verdict: "approve" | "reject" }, Empty];
  /** Every tool's state: installed, connected, authorized, available, exposed (in a running job), executing. */
  "tools.board": [Empty, ToolBoardRow[]];
  "capabilities.list": [Empty, CapabilityList];
  "memory.graph": [{ scope: "me" | "session" | "all"; sessionId?: string; at?: string }, MemGraph];
  "memory.why": [{ nodeId: string }, WhyStep[]];
  "memory.correct": [{ nodeId: string; text: string }, MemNode];
  "memory.forget": [{ nodeId: string }, Empty];
  "memory.merge": [{ a: string; b: string }, MemNode];
  "memory.export": [Empty, { markdown: string }];
  "memory.import": [{ text: string; from: string }, { added: number }];
  /** Alpha's model runner: GGUF models on this computer, run in the bundled llama-server. */
  "models.list": [Empty, ModelsOverview];
  "models.status": [Empty, RunStatus];
  "models.template": [{ path: string }, ModelTemplateInfo];
  "router.status": [Empty, RouterStatus];
  "router.interaction": [Empty, { mode: string; ready: boolean; embedder: string; examples: number; tuned: boolean; error: string; specialists: Record<string, string> }];
  "router.route": [{ request: RouteRequest }, RouteResult];
  "models.settings": [{ path: string; patch?: Partial<RunSettings>; reset?: boolean }, RunSettings];
  "models.estimate": [{ path: string; settings?: Partial<RunSettings> }, RunEstimate];
  "models.start": [{ path: string; settings?: Partial<RunSettings> }, RunStatus];
  "models.stop": [Empty, RunStatus];
  /** A Models page log: llama (the cortex's llama-server, default), network, specialists, or app (everything else). */
  "models.logs": [{ since?: number; channel?: "llama" | "network" | "specialists" | "app" }, { lines: string[]; next: number }];
  "models.folder": [{ path: string; add: boolean }, ModelFolder[]];
  "models.autostart": [{ on?: boolean }, { autostart: boolean; last: string | null }];
  "models.search": [{ query?: string; sort?: HfSort; vision?: boolean; author?: string }, HfRepo[]];
  "models.card": [{ repo: string }, HfCard];
  "models.files": [{ repo: string }, HfFile[]];
  "models.pause": [{ id: string }, ModelDownload];
  "models.resume": [{ id: string }, ModelDownload];
  "models.download": [{ repo: string; file: string }, ModelDownload];
  "models.cancel": [{ id: string }, ModelDownload];
  "models.delete": [{ path: string }, Empty];
  /** Install a newer llama.cpp build (only when the person asks). */
  "models.engineUpdate": [{ tag?: string; kind?: EngineKind }, { ok: boolean; started?: boolean; backend?: string; kinds?: EngineKind[]; note?: string }];
  "models.engineCheck": [Empty, ModelsOverview["engine"]];
  "models.enginePref": [{ pref: EngineKind | "auto" }, ModelsOverview["engine"]];
  /** Pair, fetch and smoke-test the vision projector (mmproj) for a model. */
  "models.vision": [{ path: string }, { ok: boolean; note: string }];
  /** Specialist jobs (vision, summaries, embeddings): queued, loading, running, waiting, done, failed. */
  "specialists.jobs": [Empty, SpecialistMonitor];
  "env.list": [Empty, { file: string; items: EnvItem[] }];
  "dev.status": [Empty, DevStatus];
  "dev.configure": [{ patch: Partial<DevConfig> }, DevStatus];
  "dev.keyCreate": [{ name: string }, DevKey & { key: string }];
  "dev.keyRevoke": [{ id: string }, DevStatus];
  "dev.passcode": [{ value: string }, DevStatus];
  "dev.logs": [{ since?: number }, { items: DevRequest[]; next: number }];
  "dev.tunnel": [{ on: boolean }, DevStatus];
  "env.set": [{ key: string; value: string | number | boolean | null }, EnvItem];
  "downloads.list": [Empty, Download[]];
  /** A pasted or dropped file, saved where Alpha can read it (data is base64 or a data: URL). */
  "attachments.put": [{ name: string; data: string }, AttachmentInfo];
  "picture.give": [{ sessionId: string; id: string; path: string }, { ok: boolean }];
  "attachments.info": [{ paths: string[] }, AttachmentInfo[]];
  "downloads.answer": [{ id: string; allow: boolean }, Empty];
  "settings.get": [Empty, Settings];
  "settings.set": [{ key: string; value: SettingValue }, Settings];
  "identity.get": [Empty, Identity];
  "profile.get": [Empty, Profile];
  "profile.set": [{ patch?: ProfilePatch; onboarded?: boolean }, Profile];
  "connectors.list": [Empty, Connector[]];
  "connectors.toggle": [{ id: string; enabled: boolean }, Empty];
  /** Adds an MCP server (stdio). It starts in the background; connectors.changed follows with its tools or why it failed. */
  "connectors.add": [{ name: string; command?: string; args?: string[]; env?: Record<string, string>; url?: string; headers?: Record<string, string> }, Connector];
  "connectors.remove": [{ id: string }, Empty];
  "system.info": [Empty, SystemInfo];
  "alpha.mind": [Empty, MindState];
  "alpha.sleep": [Empty, SleepReport | { slept: false; why: string }];
  "projects.clone": [{ url: string; into?: string }, { path: string; name: string }];
  "projects.overview": [Empty, ProjectInfo[]];
  "worktrees.prune": [Empty, { removed: number }];
  /** Remote Control: whether the phone page runs, and each device's link. */
  "remote.status": [Empty, { running: boolean; links: { device: string; url: string }[]; error?: string }];
  "plugins.list": [Empty, PluginView[]];
  /** Install by id (a listed or bundled one) or by source: owner/repo[/path], a URL, a folder, or name@marketplace. */
  "plugins.install": [{ id?: string; source?: string }, Empty];
  "plugins.toggle": [{ id: string; enabled: boolean }, Empty];
  "plugins.marketplaces": [Empty, string[]];
  "plugins.browse": [{ repo: string }, { name: string; repo: string; plugins: MarketPlugin[] }];
  "skills.list": [Empty, SkillInfo[]];
  "connectors.restart": [{ id: string }, Connector];
  "plugins.remove": [{ id: string }, Empty];
  /** A skill: standing instructions the cortex reads at the start of every session while it is on. */
  "skills.create": [{ name: string; description: string; instructions: string }, Connector];
  /** Adds a subscription: `{}` for app-wide events, `{ sessionId }` for one session's. Subscriptions add up; none replaces another. */
  "events.subscribe": [{ sessionId?: string }, Empty];
}

export type MethodName = keyof Methods;
export type Params<M extends MethodName> = Methods[M][0];
export type Result<M extends MethodName> = Methods[M][1];
