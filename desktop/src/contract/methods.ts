import type {
  AgentGraph, BgTask, Connector, CortexRef, Download, FileChange, Identity, MemGraph, MemNode, PermissionChoice,
  PermissionMode, PrState, Proposal, RecordEntry, Session, SessionSummary, Settings, SettingValue, SideMessage,
  MindState, ProjectInfo, ModelsOverview, RunStatus, RunSettings, RunEstimate, ModelFolder, HfRepo, HfFile, ModelDownload, SleepReport, SystemInfo, TermEntry, ToolNode, WhyStep,
} from "./types";

export type Empty = Record<string, never>;

/** Method name -> [params, result]. `serve` must implement exactly these. */
export interface Methods {
  /** Whether Alpha has finished booting (the sidecar answers this, and nothing else, while it loads). */
  "app.status": [Empty, { ready: boolean; stage: string }];
  "session.list": [Empty, { sessions: SessionSummary[]; proposals: Proposal[] }];
  "session.get": [{ id: string }, Session];
  "session.create": [{ objective: string; project: string; cortexId: string; mode: PermissionMode; constraints?: string[] }, { id: string }];
  /** Constraints Alpha remembers for a project; a new session starts with them. */
  "project.constraints": [{ project: string }, string[]];
  "session.fork": [{ id: string; fromTurnId: string }, { id: string }];
  "session.update": [{ id: string; title?: string; pinned?: boolean; archived?: boolean }, SessionSummary];
  "session.delete": [{ id: string }, Empty];
  "session.send": [{ id: string; text: string; attachments: string[] }, Empty];
  "session.pause": [{ id: string }, Empty];
  "session.resume": [{ id: string }, Empty];
  "session.setMode": [{ id: string; mode: PermissionMode }, Empty];
  "proposal.accept": [{ id: string }, { sessionId: string }];
  "proposal.dismiss": [{ id: string }, Empty];
  "permission.answer": [{ sessionId: string; askId: string; choice: PermissionChoice }, Empty];
  "decision.pin": [{ sessionId: string; entryId: string; pinned: boolean }, Empty];
  "decision.overrule": [{ sessionId: string; entryId: string; constraint: string }, RecordEntry];
  "cortex.list": [Empty, CortexRef[]];
  "cortex.switch": [{ sessionId: string; cortexId: string; newSessionsToo?: boolean }, Empty];
  /** Alpha's commands in this session so far (output included), for a Terminal pane opened later. */
  "terminal.history": [{ sessionId: string }, TermEntry[]];
  "changes.list": [{ sessionId: string }, { files: FileChange[]; pr: PrState; repo: string; base: string }];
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
  "agents.wake": [{ sessionId: string; agentId: string }, Empty];
  "tools.list": [Empty, ToolNode[]];
  "tools.review": [{ toolId: string; verdict: "approve" | "reject" }, Empty];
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
  "models.settings": [{ path: string; patch?: Partial<RunSettings>; reset?: boolean }, RunSettings];
  "models.estimate": [{ path: string; settings?: Partial<RunSettings> }, RunEstimate];
  "models.start": [{ path: string; settings?: Partial<RunSettings> }, RunStatus];
  "models.stop": [Empty, RunStatus];
  "models.logs": [{ since?: number }, { lines: string[]; next: number }];
  "models.folder": [{ path: string; add: boolean }, ModelFolder[]];
  "models.autostart": [{ on?: boolean }, { autostart: boolean; last: string | null }];
  "models.search": [{ query: string }, HfRepo[]];
  "models.files": [{ repo: string }, HfFile[]];
  "models.download": [{ repo: string; file: string }, ModelDownload];
  "models.cancel": [{ id: string }, ModelDownload];
  "models.delete": [{ path: string }, Empty];
  "downloads.list": [Empty, Download[]];
  "downloads.answer": [{ id: string; allow: boolean }, Empty];
  "settings.get": [Empty, Settings];
  "settings.set": [{ key: string; value: SettingValue }, Settings];
  "identity.get": [Empty, Identity];
  "connectors.list": [Empty, Connector[]];
  "connectors.toggle": [{ id: string; enabled: boolean }, Empty];
  /** Adds an MCP server (stdio). It starts in the background; connectors.changed follows with its tools or why it failed. */
  "connectors.add": [{ name: string; command: string; args?: string[]; env?: Record<string, string> }, Connector];
  "connectors.remove": [{ id: string }, Empty];
  "system.info": [Empty, SystemInfo];
  "alpha.mind": [Empty, MindState];
  "alpha.sleep": [Empty, SleepReport | { slept: false; why: string }];
  "projects.overview": [Empty, ProjectInfo[]];
  "worktrees.prune": [Empty, { removed: number }];
  /** Remote Control: whether the phone page runs, and each device's link. */
  "remote.status": [Empty, { running: boolean; links: { device: string; url: string }[]; error?: string }];
  "plugins.list": [Empty, { id: string; name: string; description: string; installed: boolean; skills: string[]; servers: string[] }[]];
  "plugins.install": [{ id: string }, Empty];
  "plugins.remove": [{ id: string }, Empty];
  /** A skill: standing instructions the cortex reads at the start of every session while it is on. */
  "skills.create": [{ name: string; description: string; instructions: string }, Connector];
  /** Adds a subscription: `{}` for app-wide events, `{ sessionId }` for one session's. Subscriptions add up; none replaces another. */
  "events.subscribe": [{ sessionId?: string }, Empty];
}

export type MethodName = keyof Methods;
export type Params<M extends MethodName> = Methods[M][0];
export type Result<M extends MethodName> = Methods[M][1];
