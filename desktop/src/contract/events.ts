import type { AgentGraph, BgTask, BootProgress, ContextState, Download, Mission, DevStatus, ModelDownload, RunStatus, RecordEntry, Profile, RouteInfo, SessionSummary, SettingValue, SideMessage, Turn } from "./types";

/** Server -> client notifications: {"jsonrpc":"2.0","method":"event","params":AppEvent}. */
export type AppEvent =
  | { type: "session.summary"; summary: SessionSummary }
  | { type: "app.boot"; stage: string; progress?: BootProgress }
  | { type: "app.ready" }
  | { type: "mission"; sessionId: string; mission: Mission }
  | { type: "route"; sessionId: string; route: RouteInfo }
  | { type: "profile"; profile: Profile }
  | { type: "context"; sessionId: string; context: ContextState }
  /** Something started or stopped in the background: reload tasks.list. */
  | { type: "tasks.changed" }
  | { type: "turn"; sessionId: string; turn: Turn } // appends, or replaces the turn with the same id
  | { type: "record"; sessionId: string; entry: RecordEntry }
  | { type: "agents"; sessionId: string; graph: AgentGraph }
  | { type: "memory.recalled"; sessionId: string; nodeIds: string[] }
  | { type: "task"; task: BgTask } // replaces the task with the same id; `tail` is its latest output
  | { type: "sidechat"; sessionId: string; message: SideMessage } // appends to the side thread
  | { type: "download"; download: Download }
  | { type: "terminal.command"; sessionId: string; id?: string; command: string; cwd: string }
  | { type: "terminal.output"; sessionId: string; id: string; output: string; status: "ok" | "failed" }
  | { type: "changes"; sessionId: string }
  | { type: "connectors.changed" }
  /** The model runner: a model loads, runs, stops or fails; a model download moves. */
  | { type: "models.status"; status: RunStatus }
  | { type: "models.download"; download: ModelDownload }
  | { type: "dev.status"; status: DevStatus }
  /** A cognitive cycle finished (a job reflected, or Alpha slept): how it feels now. */
  | { type: "alpha.mind"; sessionId: string; feeling: string | null; valence?: number | null; arousal?: number | null; surprise?: number; rpe?: number; outcome: string }
  | { type: "settings.changed"; key: string; value: SettingValue }
  | { type: "notify"; sessionId: string; title: string; body: string; askId?: string; screenshot?: boolean; camera?: boolean; pictureId?: string;
      /** Which "Tell me when" row it belongs to. */
      kind?: "needsMe" | "jobDone" | "testFails" | "toolReview" | "surprise" | "morning" };
