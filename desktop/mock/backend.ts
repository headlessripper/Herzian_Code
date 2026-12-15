// The mock backend: implements the contract (src/contract) over the boards' data, and plays
// a timed script of events so every screen moves the way it will with the real Herzian Code.
import type { AppEvent } from "../src/contract/events";
import type { ConnState, Transport } from "../src/rpc/client";
import type {
  BgTask, Download, Profile, LocalModel, MemGraph, ModelDownload, ModelFolder, RunStatus, PermissionChoice, PrState, RecordEntry, Session, SessionSummary, Settings, SideMessage, TermEntry, ToolNode, Turn, EnvItem, DevStatus, DevRequest,  VoiceStatus,
} from "../src/contract/types";
import { buildMemoryGraph, WHY } from "./memory-graph";
import * as S from "./scenario";

export interface MockBackend {
  handle(method: string, params: unknown): Promise<unknown>;
  onEvent(cb: (e: AppEvent) => void): () => void;
  play(): void;
  stop(): void;
}

export interface MockOptions { clock?: () => number; speed?: number; stage?: S.Stage; /** a first run: no profile yet */ fresh?: boolean }

class RpcFault extends Error {
  constructor(public code: number, message: string) { super(message); }
}

const clone = <T,>(x: T): T => structuredClone(x);

export function createMockBackend(opts: MockOptions = {}): MockBackend {
  const stage = opts.stage ?? "mid";
  const speed = opts.speed ?? 1;
  // All state lives here, one copy per backend, so tests stay isolated.
  const list: SessionSummary[] = S.sessions(stage);
  let proposals = clone(S.PROPOSALS);
  let profile: Profile = opts.fresh
    ? { name: "nate", callMe: "nate", email: "", role: "", color: "", initials: "N", systemName: "nate", onboarded: false }
    : { name: "Nate", callMe: "Nate", email: "", role: "", color: "", initials: "N", systemName: "nate", onboarded: true };
  const open = new Map<string, Session>();
  const changes = clone(S.CHANGES);
  let pr: PrState = null;
  const tasks: BgTask[] = clone(S.TASKS);
  const downloads: Download[] = clone(S.DOWNLOADS);
  const tools: ToolNode[] = clone(S.TOOLS);
  const agents = clone(S.AGENTS);
  const side: SideMessage[] = clone(S.SIDECHAT);
  const settings: Settings = S.settingsDefaults();
  const connectors = clone(S.CONNECTORS);
  let graph: MemGraph = buildMemoryGraph(7, 320);
  const listeners = new Set<(e: AppEvent) => void>();
  let timer: ReturnType<typeof setInterval> | null = null;
  let nextId = 100;
  const installed = new Set<string>();
  const models: LocalModel[] = clone(S.LOCAL_MODELS);
  const folders: ModelFolder[] = clone(S.MODEL_FOLDERS);
  let run: RunStatus = { state: "stopped", autostart: false, last: null };
  const runLog: string[] = [];
  const mdl: ModelDownload[] = [];
  const term = new Map<string, TermEntry[]>([["csv", [{ id: "tr0", command: "pytest -q tests", cwd: "", output: "1 failed, 11 passed in 0.42s", status: "failed", at: "2026-11-11T09:00:00Z" }]]]);

  const emit = (e: AppEvent) => { for (const cb of listeners) cb(clone(e)); };
  const fault = (code: number, msg: string): never => { throw new RpcFault(code, msg); };

  const session = (id: string): Session => {
    let s = open.get(id);
    if (!s) {
      const sum = list.find(x => x.id === id);
      if (!sum) fault(-32602, `no session ${id}`);
      s = id === "csv" ? S.csvSession(stage) : S.otherSession(sum!);
      s.summary = sum!;
      open.set(id, s);
    }
    return s;
  };

  const putTurn = (sid: string, turn: Turn) => {
    const s = session(sid);
    const i = s.turns.findIndex(t => t.id === turn.id);
    if (i >= 0) s.turns[i] = turn; else s.turns.push(turn);
    emit({ type: "turn", sessionId: sid, turn });
  };

  const addRecord = (sid: string, entry: RecordEntry) => {
    session(sid).record.push(entry);
    emit({ type: "record", sessionId: sid, entry });
  };

  /** A model download, also as the bubble's download manager shows it. */
  const asDownload = (d: ModelDownload): Download => ({
    id: d.id, name: d.file.split("/").pop()!, source: `Hugging Face · ${d.repo}`, why: "a model for Alpha's runner",
    sizeBytes: d.totalMb * 2 ** 20, doneBytes: d.doneMb * 2 ** 20, kind: "model", speedMbS: d.speedMbS ?? 0, etaS: d.etaS ?? null,
    note: "", error: d.error, path: d.path, verifying: d.state === "verifying",
    state: d.state === "error" ? "failed" : d.state === "verifying" ? "running" : d.state,
  });
  const mdlEmit = (d: ModelDownload) => {
    emit({ type: "models.download", download: d });
    emit({ type: "download", download: asDownload(d) });
  };
  const uploads = new Map<string, { name: string; size: number }>();
  const kindOf = (name: string) => (/\.(png|jpe?g|gif|webp|bmp)$/i.test(name) ? "image" : /\.pdf$/i.test(name) ? "pdf"
    : /\.(docx?|pptx?|xlsx?|odt|ods|odp)$/i.test(name) ? "document" : /\.[a-z0-9]+$/i.test(name) ? "text" : "folder") as "image";
  // `p` is untyped JSON from the wire; each case reads only what its method's params promise.
  const finishSoon = (d: ModelDownload) => setTimeout(() => {
    if (d.state !== "running") return;
    const f = S.HF_FILES.find(x => x.file === d.file)!;
    d.doneMb = d.totalMb; d.state = "done"; d.path = `${d.dest}/${d.file}`;
    models.push({ ...clone(S.LOCAL_MODELS[0]), path: d.path, file: d.file, name: d.file.replace(/[.]gguf$/, ""), folder: S.HOME_MODELS, own: true,
      sizeMb: f.sizeMb, quant: f.quant });
    mdlEmit(d);
  }, 150 / speed);
  const envItems: EnvItem[] = clone(S.ENV_ITEMS);
  let dev: DevStatus = clone(S.DEV_STATUS);
  const devLog: DevRequest[] = [];
  let voice: VoiceStatus = { available: true, why: "", speak: false, hear: false, preparing: null, error: "", default: "af_heart", speed: 1,
    downloadMb: 838, voices: [{ id: "af_heart", name: "Heart", accent: "American", gender: "female" }, { id: "am_michael", name: "Michael", accent: "American", gender: "male" },
      { id: "bf_emma", name: "Emma", accent: "British", gender: "female" }, { id: "bm_george", name: "George", accent: "British", gender: "male" }] };
  const devEmit = () => emit({ type: "dev.status", status: dev });
  const handlers: Record<string, (p: any) => unknown> = {
    "app.status": () => ({ ready: true, stage: "ready" }),
    "capabilities.list": () => ({
      counts: { exposed: 0, available: 3, heldBack: 0, registered: 3, specialists: 1, agents: 1, skills: 1, plugins: 1, providers: 2, unavailable: 1 },
      items: [
        { id: "read_file", name: "read_file", description: "Read a file", provider: "builtin", category: "files", kind: "tool", tool: "read_file", state: "available", reason: "", permission: "allow" },
        { id: "git_log", name: "git_log", description: "Git history", provider: "builtin", category: "git", kind: "tool", tool: "git_log", state: "available", reason: "", permission: "allow" },
        { id: "web_fetch", name: "web_fetch", description: "Fetch a page", provider: "builtin", category: "web", kind: "tool", tool: "web_fetch", state: "available", reason: "", permission: "ask" },
        { id: "specialist:vision", name: "vision specialist", description: "sees images for a model that cannot", provider: "specialist", category: "vision", kind: "specialist", tool: "describe_image", state: "available", reason: "", permission: "" },
        { id: "agent:reviewer", name: "Reviewer", description: "reviews a change", provider: "agent", category: "agents", kind: "agent", tool: "deploy_agent", state: "available", reason: "", permission: "" },
        { id: "skill:pr-review", name: "pr-review", description: "review a pull request", provider: "plugin:github", category: "skills", kind: "skill", tool: "use_skill", state: "available", reason: "", permission: "" },
        { id: "plugin:github", name: "plugin GitHub", description: "Brings 1 skills, 1 servers.", provider: "plugin:github", category: "plugins", kind: "provider", tool: "", state: "disabled", reason: "installed but turned off in Settings > Customize > Plugins", permission: "" },
        { id: "mcp:slack", name: "MCP server slack", description: "0 tools", provider: "mcp:slack", category: "MCP", kind: "provider", tool: "", state: "disconnected", reason: "failed to start", permission: "" },
      ],
    }),
    "gpu.status": () => ({ gpu: { name: "NVIDIA GeForce RTX 4060 Laptop GPU", total: 8188, free: 2100 }, on: true, forceCpu: false, budgetMb: 2100,
      helpers: [{ name: "embed", device: "gpu", needMb: 935, perMin: 2.4, cpuMs: 120, gpuMs: 20, moveMs: 3000, savesMs: 72000 },
                { name: "chat", device: "cpu", needMb: 716, perMin: 0.4, cpuMs: 1500, gpuMs: 250, moveMs: 3000, savesMs: 150000 }],
      moves: [{ at: Date.now() / 1000 - 60, helper: "embed", to: "gpu", why: "fits at boot" }] }),
    "gpu.hint": () => ({ ok: true }),
    "permissions.status": () => ({ platform: "win32", items: [
      { id: "microphone", label: "Microphone", why: "Voice mode and dictation hear you through it.", state: "allowed", detail: "Windows allows it.", settings: "ms-settings:privacy-microphone" },
      { id: "camera", label: "Camera", why: "Take a photo, in the composer's + menu, uses it.", state: "off-for-desktop-apps", detail: "On, but \"Let desktop apps access\" it is off, and Herzian is a desktop app.", settings: "ms-settings:privacy-webcam" },
      { id: "notifications", label: "Notifications", why: "Herzian tells you when a long task finishes or needs you.", state: "allowed", detail: "Windows shows notifications.", settings: "ms-settings:notifications" },
    ] }),
    "permissions.open": p => ({ ok: true, opened: `ms-settings:${String(p.id)}` }),
    "voice.status": () => voice,
    "voice.prepare": () => { voice = { ...voice, speak: true, hear: true, downloadMb: 0 }; setTimeout(() => emit({ type: "voice.status", status: voice }), 50 / speed); return voice; },
    "voice.speak": p => { const id = String(p.id || "v1"); setTimeout(() => emit({ type: "voice.audio", id, seq: 0, last: true }), 30 / speed); return { id, chars: String(p.text ?? "").length }; },
    "voice.stop": () => ({ ok: true }),
    "voice.transcribe": () => ({ text: "Show me what changed today", ms: 120 }),
    "session.list": () => ({ sessions: list.filter(s => !s.archived), proposals }),
    "session.get": p => ({ ...session(p.id), context: { used: 14200, window: 32768, compactions: 1, saved: 22100, spent: 61800 } }),
    "session.create": p => {
      const id = `s${nextId++}`;
      const sum: SessionSummary = { id, title: String(p.objective).slice(0, 60), project: p.project, status: "running", pinned: false, archived: false, updatedAt: new Date(opts.clock?.() ?? Date.now()).toISOString(), elapsed: "now", group: "Today", detail: "step 1 of 200" };
      list.unshift(sum);
      const s = S.otherSession(sum);
      s.mission.objective = p.objective;
      s.mission.cortex = S.CORTEXES.find(c => c.id === p.cortexId) ?? S.CORTEXES[0];
      s.mode = p.mode;
      s.turns = [{ kind: "user", id: `${id}-t1`, text: p.objective, ...(p.attachments?.length ? { attachments: p.attachments } : {}) }];
      s.record = (p.constraints ?? []).map((text: string, i: number) => ({ id: `${id}-con-${i}`, kind: "constraint" as const, text, by: "Nate", step: 0, status: "reliable" as const }));
      s.mission.counts.constraints = s.record.length;
      open.set(id, s);
      emit({ type: "session.summary", summary: sum });
      return { id };
    },
    "session.fork": p => {
      const src = session(p.id);
      const i = src.turns.findIndex(t => t.id === p.fromTurnId);
      if (i < 0) fault(-32602, `no turn ${p.fromTurnId}`);
      const id = `s${nextId++}`;
      const sum: SessionSummary = { ...src.summary, id, title: `${src.summary.title} (fork)`, pinned: false, status: "idle", elapsed: "now", group: "Today" };
      list.unshift(sum);
      open.set(id, { ...clone(src), summary: sum, turns: clone(src.turns.slice(0, i + 1)) });
      emit({ type: "session.summary", summary: sum });
      return { id };
    },
    "session.update": p => {
      const sum = list.find(s => s.id === p.id) ?? fault(-32602, `no session ${p.id}`);
      if (p.title !== undefined) sum.title = p.title;
      if (p.pinned !== undefined) sum.pinned = p.pinned;
      if (p.archived !== undefined) sum.archived = p.archived;
      emit({ type: "session.summary", summary: sum });
      return sum;
    },
    "session.delete": p => {
      const i = list.findIndex(s => s.id === p.id);
      if (i < 0) fault(-32602, `no session ${p.id}`);
      list.splice(i, 1);
      open.delete(p.id);
      return {};
    },
    "session.send": p => {
      putTurn(p.id, { kind: "user", id: `u${nextId++}`, text: p.text, ...(p.attachments?.length ? { attachments: p.attachments } : {}) });
      return {};
    },
    "session.pause": p => { const s = session(p.id); s.summary.status = "idle"; emit({ type: "session.summary", summary: s.summary }); return {}; },
    "session.resume": p => { const s = session(p.id); s.summary.status = "running"; emit({ type: "session.summary", summary: s.summary }); return {}; },
    "session.setMode": p => { session(p.id).mode = p.mode; return {}; },
    "session.setStyle": p => { session(p.id).style = p.style; return {}; },
    "proposal.accept": p => {
      const pr = proposals.find(x => x.id === p.id) ?? fault(-32602, `no proposal ${p.id}`);
      proposals = proposals.filter(x => x.id !== p.id);
      const { id } = handlers["session.create"]({ objective: pr.title, project: pr.project, cortexId: S.CORTEXES[0].id, mode: "default" }) as { id: string };
      return { sessionId: id };
    },
    "proposal.dismiss": p => { proposals = proposals.filter(x => x.id !== p.id); return {}; },
    "permission.answer": p => {
      const s = session(p.sessionId);
      const ask = s.turns.find(t => t.kind === "ask" && t.askId === p.askId);
      if (!ask || ask.kind !== "ask") fault(-32602, `no ask ${p.askId}`);
      if (ask!.kind === "ask" && ask!.answered) return {}; // answered already: the first answer stands
      const answered = { ...(ask as Extract<Turn, { kind: "ask" }>), answered: p.choice as PermissionChoice };
      putTurn(p.sessionId, answered);
      if (p.choice !== "deny") {
        setTimeout(() => {
          const tid = `tr${nextId++}`;
          const out = `Successfully installed ${answered.command.split(" ").pop()!.replace("==", "-")}`;
          emit({ type: "terminal.command", sessionId: p.sessionId, id: tid, command: answered.command, cwd: s.worktree });
          emit({ type: "terminal.output", sessionId: p.sessionId, id: tid, output: out, status: "ok" });
          term.set(p.sessionId, [...(term.get(p.sessionId) ?? []), { id: tid, command: answered.command, cwd: s.worktree, output: out, status: "ok", at: new Date().toISOString() }]);
          putTurn(p.sessionId, { kind: "alpha", id: `a${nextId++}`, step: s.mission.step + 1, text: "Installed. Benchmarking the buffer…" });
        }, 1200 / speed);
      }
      return {};
    },
    "decision.pin": p => {
      const e = session(p.sessionId).record.find(r => r.id === p.entryId) ?? fault(-32602, `no entry ${p.entryId}`);
      e.pinned = p.pinned;
      emit({ type: "record", sessionId: p.sessionId, entry: e });
      return {};
    },
    "decision.overrule": p => {
      const s = session(p.sessionId);
      const e = s.record.find(r => r.id === p.entryId) ?? fault(-32602, `no entry ${p.entryId}`);
      e.status = "contradicted";
      const c: RecordEntry = { id: `r-con-${nextId++}`, kind: "constraint", text: p.constraint, by: "Nate", step: s.mission.step, status: "reliable" };
      addRecord(p.sessionId, c);
      s.mission.counts.constraints += 1;
      emit({ type: "mission", sessionId: p.sessionId, mission: s.mission });
      return c;
    },
    "cortex.list": () => run.state === "running"
      ? [{ id: "llama-server", label: "llama-server (local)", where: "local", detail: `${run.name} \u00b7 port ${run.port}`, available: true }, ...S.CORTEXES]
      : S.CORTEXES,
    "cortex.models": p => ({ models: (S.CORTEXES.find(x => x.id.startsWith(p.provider))?.suggest ?? []).map(id => ({ id, label: id })) }),
    "cortex.setModel": p => { const c = S.CORTEXES.find(x => (x.provider ?? x.id) === p.provider); if (c) c.model = p.model; return clone(c ?? { id: p.provider, label: p.provider, where: "remote" }); },
    "cortex.setKey": p => { const c = S.CORTEXES.find(x => (x.provider ?? x.id) === p.provider); if (c && p.key) { c.hasKey = true; c.available = true; delete c.note; } return clone(c ?? { id: p.provider, label: p.provider, where: "remote" }); },
    "cortex.setUrl": p => clone(S.CORTEXES.find(x => (x.provider ?? x.id) === p.provider) ?? { id: p.provider, label: p.provider, where: "local" }),
    "cortex.test": p => { const c = S.CORTEXES.find(x => x.id === p.cortexId); return c?.available ? { ok: true, reply: "ready" } : { ok: false, error: "not set up yet" }; },
    "project.constraints": p => clone(S.PROJECT_CONSTRAINTS[p.project] ?? []),
    "cortex.switch": p => {
      const c = S.CORTEXES.find(x => x.id === p.cortexId) ?? fault(-32602, `no cortex ${p.cortexId}`);
      if (!c.available) fault(-32602, `${c.label} is not available yet`);
      const ids = p.everywhere ? list.filter(x => !x.archived).map(x => x.id) : [p.sessionId];
      for (const id of ids) {
        const s = session(id);
        s.mission.cortex = c;
        emit({ type: "mission", sessionId: id, mission: s.mission });
      }
      if (p.everywhere || p.newSessionsToo) settings["code.defaultCortex"] = p.cortexId;
      return { cortexId: p.cortexId, sessions: ids.length };
    },
    "terminal.history": p => { session(p.sessionId); return term.get(p.sessionId) ?? []; },
    "changes.list": () => ({ files: changes, pr, repo: "nategreat/csvio", base: "main", git: true }),
    "changes.init": () => ({}),
    "changes.hunk": p => {
      const h = changes.find(f => f.path === p.path)?.hunks.find(x => x.id === p.hunkId) ?? fault(-32602, `no hunk ${p.hunkId}`);
      h.state = p.action === "accept" ? "accepted" : "reverted";
      emit({ type: "changes", sessionId: p.sessionId });
      return {};
    },
    "changes.commit": () => ({ sha: "4f2a9c1" }),
    "changes.push": () => ({}),
    "changes.pr": p => {
      pr = { url: "https://github.com/nategreat/csvio/pull/12", ci: "pending", draft: Boolean(p.draft) };
      emit({ type: "changes", sessionId: p.sessionId });
      return { url: pr.url! };
    },
    "changes.land": () => ({}),
    "tasks.list": p => tasks.filter(t => !p?.sessionId || t.sessionId === p.sessionId || t.sessionId === ""),
    "tasks.stop": p => {
      const t = tasks.find(x => x.id === p.id) ?? fault(-32602, `no task ${p.id}`);
      t.status = "stopped";
      emit({ type: "task", task: t });
      return {};
    },
    "tasks.keepAwake": p => {
      const t = tasks.find(x => x.id === p.id) ?? fault(-32602, `no task ${p.id}`);
      t.keepAwake = p.on;
      emit({ type: "task", task: t });
      return {};
    },
    "sidechat.history": () => side,
    "sidechat.send": p => {
      const said: SideMessage = { role: "user", text: p.text };
      side.push(said);
      emit({ type: "sidechat", sessionId: p.sessionId, message: said });
      setTimeout(() => {
        const reply: SideMessage = { role: "alpha", text: "Noted. That doesn't change the job unless you add it to the mission." };
        side.push(reply);
        emit({ type: "sidechat", sessionId: p.sessionId, message: reply });
      }, 800 / speed);
      return {};
    },
    "sidechat.toSession": p => { addRecord(p.sessionId, { id: `r-con-${nextId++}`, kind: "constraint", text: p.text, by: "Nate", step: session(p.sessionId).mission.step, status: "reliable" }); return {}; },
    "agents.graph": () => agents,
    "agents.stop": p => {
      const a = agents.agents.find(x => x.id === p.agentId) ?? fault(-32602, `no agent ${p.agentId}`);
      a.state = "done";
      emit({ type: "agents", sessionId: p.sessionId, graph: agents });
      return {};
    },
    "agents.wake": p => {
      const a = agents.agents.find(x => x.id === p.agentId) ?? fault(-32602, `no agent ${p.agentId}`);
      a.state = "running";
      a.spawnedBy = "alpha";
      emit({ type: "agents", sessionId: p.sessionId, graph: agents });
      return {};
    },
    "agents.deploy": p => {
      const prof = agents.agents.find(x => x.id === p.agentId) ?? fault(-32602, `no agent ${p.agentId}`);
      if (!p.objective.trim()) fault(-32602, "say what the agent should do");
      const id = `ag-${nextId++}`;
      agents.agents.push({ ...prof, id, objective: p.objective, state: "running", step: 0, spawnedBy: "alpha", kind: "run", log: [], profile: prof.id });
      emit({ type: "agents", sessionId: p.sessionId, graph: agents });
      return { id };
    },
    "agents.list": () => agents.agents.filter(a => a.state === "resting").map(a => ({ id: a.id, role: a.role, description: a.objective, tools: a.tools, kind: a.kind ?? "preset" })),
    "agents.save": p => {
      const id = p.agent.id ?? `my-${p.agent.role.toLowerCase().replace(/[^a-z0-9]+/g, "-")}`;
      agents.agents = agents.agents.filter(a => a.id !== id);
      agents.agents.push({ id, role: p.agent.role, cortex: "", objective: p.agent.description, step: 0, maxSteps: p.agent.maxSteps ?? 40, track: [0, 0], state: "resting", tools: p.agent.tools, jobs: 0, kind: "custom" });
      emit({ type: "agents", sessionId: "csv", graph: agents });
      return { ...p.agent, id };
    },
    "agents.delete": p => { agents.agents = agents.agents.filter(a => a.id !== p.id); emit({ type: "agents", sessionId: "csv", graph: agents }); return {}; },
    "tools.list": () => tools,
    "tools.review": p => {
      const t = tools.find(x => x.id === p.toolId) ?? fault(-32602, `no tool ${p.toolId}`);
      if (p.verdict === "approve") { t.kind = "forged"; t.stage = "registered"; } else t.stage = "retired";
      return {};
    },
    "memory.graph": p => {
      if (!p?.at) return graph;
      return { ...graph, nodes: graph.nodes.filter(n => n.born <= p.at), edges: graph.edges, asOf: p.at };
    },
    "memory.why": p => WHY[p.nodeId] ?? [{ text: "Alpha lived it", source: "lived", where: "a session", when: "Oct" }],
    "memory.correct": p => {
      const n = graph.nodes.find(x => x.id === p.nodeId) ?? fault(-32602, `no node ${p.nodeId}`);
      n.label = p.text; n.source = "told"; n.contradicted = false;
      return n;
    },
    "memory.forget": p => {
      graph = { ...graph, nodes: graph.nodes.filter(n => n.id !== p.nodeId), edges: graph.edges.filter(e => e.a !== p.nodeId && e.b !== p.nodeId) };
      return {};
    },
    "memory.merge": p => {
      const a = graph.nodes.find(x => x.id === p.a) ?? fault(-32602, `no node ${p.a}`);
      handlers["memory.forget"]({ nodeId: p.b });
      a.strength = Math.min(1, a.strength + 0.05);
      return a;
    },
    "memory.export": () => ({ markdown: graph.nodes.slice(0, 50).map(n => `- ${n.label} (${n.source})`).join("\n") }),
    "memory.import": p => {
      const lines = String(p.text).split(/\r?\n/).map(s => s.replace(/^[-*]\s*/, "").trim()).filter(Boolean);
      for (const l of lines) graph.nodes.push({ id: `m-imp-${nextId++}`, label: l, kind: "fact", source: "told", strength: 0.5, stale: false, born: "2026-11-10" });
      return { added: lines.length };
    },
    "models.list": () => ({ engine: { found: true, path: "resources/llama/llama-server.exe", version: "b11295", backend: "cuda" }, folders, models,
      status: run, downloads: mdl,
      gpus: [{ name: "NVIDIA GeForce RTX 4060 Laptop GPU", vramMb: 8188, usedMb: run.state === "running" ? 6400 : 300, util: 4, tempC: 48, watts: 12, driver: "591.44", apps: [] }],
      memory: { totalMb: 32000, usedMb: 14000 } }),
    "models.status": () => run,
    "models.settings": p => {
      const m = models.find(x => x.path === p.path) ?? fault(-32602, `no model ${p.path}`);
      if (p.reset) m.settings = S.runDefaults();
      else if (p.patch) {
        if (p.patch.port != null && (p.patch.port < 1 || p.patch.port > 65535)) fault(-32000, "port must be at least 1 and at most 65535");
        m.settings = { ...m.settings, ...p.patch };
      }
      return m.settings;
    },
    "models.estimate": p => {
      const m = models.find(x => x.path === p.path) ?? fault(-32602, `no model ${p.path}`);
      const s = { ...m.settings, ...(p.settings ?? {}) };
      const kv = Math.round(m.kvMbPer1k * (s.context || m.trainedContext) / 1024 * (s.cacheK === "q8_0" ? 0.53 : s.cacheK === "q4_0" ? 0.28 : 1));
      return { weightsMb: m.sizeMb, kvMb: kv, totalMb: m.sizeMb + kv + 300 + s.ubatch / 2 };
    },
    "models.start": p => {
      const m = models.find(x => x.path === p.path) ?? fault(-32000, `no model file ${p.path}`);
      if (p.settings) m.settings = { ...m.settings, ...p.settings };
      runLog.length = 0;
      runLog.push(`$ llama-server -m ${m.path} --port ${m.settings.port} -c ${m.settings.context}`, "load_tensors: offloading 32 layers to GPU");
      run = { state: "loading", model: m.path, name: m.file, port: m.settings.port, url: `http://127.0.0.1:${m.settings.port}`, since: Date.now() / 1000,
        progress: 0.2, settings: m.settings, autostart: run.autostart, last: m.path };
      emit({ type: "models.status", status: run });
      setTimeout(() => {
        if (run.state !== "loading" || run.model !== m.path) return;
        runLog.push("main: server is listening on http://127.0.0.1:" + m.settings.port);
        run = { ...run, state: "running", progress: 1, ready: Date.now() / 1000 };
        emit({ type: "models.status", status: run });
      }, 120 / speed);
      return run;
    },
    "models.stop": () => {
      run = { state: "stopped", autostart: run.autostart, last: run.last };
      runLog.push("[runner] stopped");
      emit({ type: "models.status", status: run });
      return run;
    },
    "models.logs": p => {
      const log = !p.channel || p.channel === "llama" ? runLog
        : p.channel === "network" ? ["10:02:11 POST   200    412 ms  http://127.0.0.1:8081/v1/chat/completions", "10:02:13 GET    200     38 ms  https://huggingface.co/api/models"]
        : p.channel === "specialists" ? ["10:01:58 [chat] main: server is listening on http://127.0.0.1:8081", "10:01:59 [embed] main: model loaded"]
        : ["10:01:55 INFO    herzian.gpu: GPU broker: embed -> gpu (fits at boot)", "10:01:56 [stdout] Herzian Code ready"];
      return { lines: log.slice(p.since ?? 0), next: log.length };
    },
    "router.status": () => ({
      summarize: { order: ["specialist", "internal", "extractive", "none"], serving: { name: "specialist", can: ["summarize", "review", "extract"], where: "local", model: "qwen3-1.7b" },
        ranked: ["specialist", "extractive", "internal"],
        stats: { specialist: { calls: 14, fails: 1, ms: 820, model: "qwen3-1.7b", judged: 13, quality: 0.81, confidence: 0.7, cost: 0.12, suitability: 0.78 },
          extractive: { calls: 3, fails: 0, ms: 4, model: "", judged: 3, quality: 0.55, confidence: 0.9, cost: 0, suitability: 0.6 } } },
      review: { order: ["specialist", "reasoner", "internal", "none"], serving: null, ranked: ["internal"], stats: {} },
    }),
    "router.interaction": () => ({ mode: "auto", ready: true, embedder: "needle3", examples: 120, tuned: false, error: "",
      specialists: { chat: "started", embed: "started" } }),
    "router.route": p => ({ need: { role: "summarize", capability: "text", modality: "text", difficulty: "easy", reason: "a summary was asked for" },
      result: String(p.request.text ?? "").trim().slice(0, 80), backend: "extractive", verdict: { quality: 0.55, confidence: 0.9, cost: 0, suitability: 0.6, notes: "" } }),
    "models.folder": p => {
      if (p.add) { if (!folders.some(f => f.path === p.path)) folders.push({ path: p.path, builtin: false, exists: true, own: false }); }
      else folders.splice(0, folders.length, ...folders.filter(f => f.builtin || f.path !== p.path));
      return folders;
    },
    "models.autostart": p => { if (p.on != null) run = { ...run, autostart: p.on }; return { autostart: run.autostart, last: run.last ?? null }; },
    "models.search": p => S.HF_REPOS.filter(r => (!p.query || r.repo.toLowerCase().includes(String(p.query).toLowerCase())) && (!p.vision || r.vision)),
    "env.list": () => ({ file: "C:/Users/you/AppData/Roaming/Herzian Code/alpha_code/settings.env", items: envItems }),
    "env.set": p => {
      const it = envItems.find(x => x.key === p.key) ?? fault(-32000, `${p.key} is not one of Alpha's settings`);
      if (p.value == null || p.value === "") { it.value = it.default; it.source = "default"; return it; }
      const v = String(p.value);
      if ((it.type === "int" && !/^-?\d+$/.test(v)) || (it.type === "float" && Number.isNaN(Number(v)))) fault(-32000, `${p.key} needs a ${it.type}`);
      it.value = v; it.source = "you";
      return it;
    },
    "dev.status": () => dev,
    "dev.configure": p => {
      if (p.patch.port === 7841) fault(-32000, "7841 is Herzian Code's own backend; pick another port");
      dev = { ...dev, config: { ...dev.config, ...p.patch } };
      if ("enabled" in p.patch) dev.running = !!p.patch.enabled;
      dev.local = `http://127.0.0.1:${dev.config.port}`;
      dev.lan = dev.config.lan ? [`http://192.168.1.20:${dev.config.port}`] : [];
      dev.domain = dev.config.domain ? (dev.config.domain.startsWith("http") ? dev.config.domain : `https://${dev.config.domain}`) : "";
      if (dev.running && !devLog.length) devLog.push({ at: Date.now() / 1000, ip: "127.0.0.1", who: "local", method: "GET", path: "/v1/models", model: "", status: 200, ms: 3, tokens: 0 });
      devEmit();
      return dev;
    },
    "dev.keyCreate": p => {
      const id = `k${nextId++}`, key = `sk-alpha-mock${id}secret`;
      const k = { id, name: p.name || "key", prefix: key.slice(0, 13) + "…", created: Date.now() / 1000, lastUsed: null, requests: 0, tokens: 0 };
      dev = { ...dev, keys: [...dev.keys, k] };
      devEmit();
      return { ...k, key };
    },
    "dev.keyRevoke": p => { dev = { ...dev, keys: dev.keys.filter(k => k.id !== p.id) }; devEmit(); return dev; },
    "dev.passcode": p => { dev = { ...dev, passcode: !!p.value }; devEmit(); return dev; },
    "dev.logs": p => ({ items: devLog.slice(p.since ?? 0), next: devLog.length }),
    "dev.tunnel": p => {
      if (!dev.tunnelAvailable) fault(-32000, "install cloudflared (Cloudflare's tunnel client) to get a public address, or use your own domain");
      dev = { ...dev, tunnel: p.on ? "https://quiet-alpha-mock.trycloudflare.com" : "" };
      devEmit();
      return dev;
    },
    "models.card": p => ({ ...S.HF_CARD, repo: p.repo, url: "https://huggingface.co/" + p.repo }),
    "models.pause": p => {
      const d = mdl.find(x => x.id === p.id) ?? fault(-32000, "no download " + p.id);
      if (d.state === "running") d.state = "paused";
      mdlEmit(d);
      return d;
    },
    "models.resume": p => {
      const d = mdl.find(x => x.id === p.id) ?? fault(-32000, "no download " + p.id);
      if (d.state === "paused" || d.state === "error") { d.state = "running"; finishSoon(d); }
      mdlEmit(d);
      return d;
    },
    "models.files": () => S.HF_FILES,
    "models.download": p => {
      const f = S.HF_FILES.find(x => x.file === p.file) ?? fault(-32000, `${p.repo} has no file ${p.file}`);
      const d: ModelDownload = { id: `md${nextId++}`, repo: p.repo, file: p.file, parts: f.parts, dest: `${S.HOME_MODELS}/${p.repo}`, totalMb: f.sizeMb,
        doneMb: 0, state: "running", error: "" };
      mdl.push(d);
      mdlEmit(d);
      finishSoon(d);
      return d;
    },
    "models.cancel": p => {
      const d = mdl.find(x => x.id === p.id) ?? fault(-32000, `no download ${p.id}`);
      if (d.state === "running" || d.state === "paused" || d.state === "error") d.state = "cancelled";
      mdlEmit(d);
      return d;
    },
    "models.delete": p => {
      const i = models.findIndex(x => x.path === p.path);
      if (i < 0 || !models[i].own) fault(-32000, "only models Herzian Code downloaded can be deleted here; remove the folder instead");
      models.splice(i, 1);
      return {};
    },
    "downloads.list": () => [...downloads, ...mdl.filter(d => d.state !== "cancelled").map(asDownload)],
    "attachments.put": p => {
      const path = `C:/Users/nate/.alpha_code/attachments/${p.name}`;
      const size = Math.round((String(p.data).split(",").pop()!.length * 3) / 4);
      uploads.set(path, { name: p.name, size });
      const kind = kindOf(p.name);
      return { path, name: p.name, kind, size, ...(kind === "image" ? { thumb: "data:image/png;base64,iVBORw0KGgo=" } : {}) };
    },
    "picture.give": () => ({ ok: true }),
    "attachments.info": p => (p.paths as string[]).map(path => {
      const name = path.split(/[\\/]/).pop()!;
      const kind = kindOf(name);
      return { path, name, kind, size: uploads.get(path)?.size ?? 2048, ...(kind === "image" ? { thumb: "data:image/png;base64,iVBORw0KGgo=" } : {}) };
    }),
    "downloads.answer": p => {
      const d = downloads.find(x => x.id === p.id) ?? fault(-32602, `no download ${p.id}`);
      d.state = p.allow ? "running" : "cancelled";
      emit({ type: "download", download: d });
      return {};
    },
    "settings.get": () => settings,
    "settings.set": p => {
      if (p.key.startsWith("apiKey.")) {                       // a key goes to the credential store: only "has a key" comes back
        const k = `hasKey.${p.key.slice(7)}`;
        settings[k] = !!p.value;
        emit({ type: "settings.changed", key: k, value: !!p.value });
        return settings;
      }
      settings[p.key] = p.value; emit({ type: "settings.changed", key: p.key, value: p.value }); return settings;
    },
    "identity.get": () => S.IDENTITY,
    "profile.get": () => profile,
    "profile.set": p => {
      const n = { ...profile, ...(p.patch ?? {}), ...(p.onboarded != null ? { onboarded: p.onboarded } : {}) };
      const words = n.name.split(/[\s._-]+/).filter(Boolean);
      profile = { ...n, initials: words.length ? (words[0][0] + (words.length > 1 ? words[words.length - 1][0] : "")).toUpperCase() : "?" };
      emit({ type: "profile", profile });
      return profile;
    },
    "connectors.list": () => connectors,
    "connectors.toggle": p => {
      const c = connectors.find(x => x.id === p.id) ?? fault(-32602, `no connector ${p.id}`);
      c.enabled = p.enabled;
      return {};
    },
    "connectors.add": p => {
      if (!p.name.trim() || !(p.command?.trim() || p.url?.trim())) fault(-32602, "an MCP server needs a name and a command (or a URL)");
      const c = { id: `mcp${nextId++}`, name: p.name, kind: "mcp" as const, enabled: true, tools: [], perms: "run", note: "starting…",
        command: p.url || [p.command, ...(p.args ?? [])].join(" ") };
      connectors.push(c);
      setTimeout(() => { c.tools = ["read_file"] as never; delete (c as { note?: string }).note; emit({ type: "connectors.changed" }); }, 50 / speed);
      return c;
    },
    "connectors.remove": p => {
      const i = connectors.findIndex(x => x.id === p.id);
      if (i < 0) fault(-32602, `no connector ${p.id}`);
      connectors.splice(i, 1);
      return {};
    },
    "skills.create": p => {
      if (!p.name.trim() || !p.instructions.trim()) fault(-32602, "a skill needs a name and instructions");
      const c = { id: `skill${nextId++}`, name: p.name, kind: "skill" as const, enabled: true, tools: [], perms: p.description || p.instructions, note: "yours" };
      connectors.push(c);
      return c;
    },
    "system.info": () => S.systemInfo(beat),
    "alpha.mind": () => S.mindState(slept),
    "alpha.sleep": () => { slept = S.SLEEP; return slept; },
    "projects.clone": p => { const name = String(p.url).split("/").pop()!.replace(/[.]git$/, ""); return { path: `${(p.into as string) || "C:/Users/nate/Documents"}/${name}`, name }; },
    "projects.overview": () => S.PROJECTS,
    "worktrees.prune": () => ({ removed: 1 }),
    "remote.status": () => (settings["code.remoteControl"] ? { running: true, links: [{ device: "This phone", url: "http://192.168.0.10:7843/?t=demo" }] } : { running: false, links: [] }),
    "plugins.list": () => S.PLUGINS.map(p => ({ ...p, installed: installed.has(p.id) })),
    "plugins.install": p => { installed.add(p.id ?? String(p.source).split("/").pop() ?? ""); return {}; },
    "plugins.toggle": p => { const x = S.PLUGINS.find(q => q.id === p.id); if (x) (x as { enabled?: boolean }).enabled = p.enabled; return {}; },
    "plugins.marketplaces": () => ["anthropics/claude-plugins-official", "obra/superpowers-marketplace"],
    "plugins.browse": p => ({ name: p.repo, repo: p.repo, plugins: [
      { name: "code-review", description: "Review a diff for bugs before it lands.", source: `${p.repo}/plugins/code-review` },
      { name: "frontend-design", description: "Distinctive, production-grade UI.", source: `${p.repo}/plugins/frontend-design` }] }),
    "skills.list": () => [],
    "connectors.restart": p => { const c = connectors.find(x => x.id === p.id) ?? fault(-32602, `no connector ${p.id}`); return c; },
    "plugins.remove": p => { installed.delete(p.id); return {}; },
    "events.subscribe": () => ({}),
  };

  // The script `play()` loops through: a long job that keeps moving.
  let beat = 0;
  let slept: import("../src/contract/types").SleepReport | null = null;
  const script: (() => void)[] = [
    () => { const s = session("csv"); s.mission.minutes = Math.min(s.mission.maxMinutes, s.mission.minutes + 1); emit({ type: "mission", sessionId: "csv", mission: s.mission }); },
    () => emit({ type: "memory.recalled", sessionId: "csv", nodeIds: ["m-lf", "m-tests", "m-env"].slice(0, 1 + (beat % 3)) }),
    () => { const t = tasks.find(x => x.id === "inv")!; t.tail = [...t.tail, `grep -n read_csv csvio/export.py · beat ${beat}`].slice(-200); emit({ type: "task", task: t }); },
    () => {
      const d = downloads.find(x => x.id === "d-qwen")!;
      if (d.state === "running") {
        d.doneBytes = Math.min(d.sizeBytes, d.doneBytes + 0.1e9);
        if (d.doneBytes >= d.sizeBytes) d.state = "done";
        emit({ type: "download", download: d });
      }
    },
  ];

  return {
    async handle(method, params) {
      const h = handlers[method];
      if (!h) throw new RpcFault(-32601, `no such method: ${method}`);
      return clone(h(params ?? {}));
    },
    onEvent(cb) { listeners.add(cb); return () => { listeners.delete(cb); }; },
    play() {
      if (timer) return;
      timer = setInterval(() => { script[beat % script.length](); beat++; }, 2500 / speed);
    },
    stop() { if (timer) clearInterval(timer); timer = null; },
  };
}

/** `push` hands the app an event as if the backend sent it (tests). */
export type MemoryTransport = Transport & { setState(s: ConnState): void; push(e: AppEvent): void };

/** JSON-RPC frames in-process: for tests and the browser dev fallback (?mock=inproc). */
export function createMemoryTransport(backend: MockBackend): MemoryTransport {
  const msg: ((t: string) => void)[] = [];
  const st: ((s: ConnState) => void)[] = [];
  let up = true;
  const deliver = (o: unknown) => { const text = JSON.stringify(o); for (const cb of msg) cb(text); };
  const off = backend.onEvent(e => { if (up) deliver({ jsonrpc: "2.0", method: "event", params: e }); });
  return {
    send(text) {
      if (!up) return;
      const req = JSON.parse(text) as { id: number; method: string; params: unknown };
      backend.handle(req.method, req.params).then(
        result => { if (up) deliver({ jsonrpc: "2.0", id: req.id, result }); },
        (err: { code?: number; message?: string }) => { if (up) deliver({ jsonrpc: "2.0", id: req.id, error: { code: err.code ?? -32603, message: err.message ?? "error" } }); },
      );
    },
    onMessage(cb) { msg.push(cb); },
    onState(cb) { st.push(cb); },
    close() { up = false; off(); },
    setState(s) { up = s === "open"; for (const cb of st) cb(s); },
    push(e) { deliver({ jsonrpc: "2.0", method: "event", params: e }); },
  };
}
