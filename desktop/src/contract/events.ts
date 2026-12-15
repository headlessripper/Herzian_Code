import type { AgentGraph, BgTask, BootProgress, ContextState, Download, Mission, DevStatus, BackendUpdateStatus, ModelDownload, ModelsOverview, RunStatus, SpecialistJob, RecordEntry, Profile, RouteInfo, SessionSummary, SettingValue, SideMessage, Turn, VoiceProgress, VoiceStatus } from "./types";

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
  /** The reply the model is writing right now, in pieces: `reset` starts a new one; the next turn replaces it. */
  | { type: "stream"; sessionId: string; reset?: boolean; text?: string; thinking?: string; activity?: string }
  | { type: "record"; sessionId: string; entry: RecordEntry }
  /** Speech for voice.speak's id: a WAV (base64) per chunk, in order; `last` ends it (with `error` if it failed). */
  | { type: "voice.audio"; id: string; seq: number; audio?: string; rate?: number; last: boolean; error?: string }
  | { type: "voice.progress"; progress: VoiceProgress }
  | { type: "voice.status"; status: VoiceStatus }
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
  /** The llama.cpp engine update's progress (models.engineUpdate). */
  | { type: "app.update"; update: BackendUpdateStatus }
  | { type: "models.engine"; progress: NonNullable<ModelsOverview["engine"]["update"]> }
  /** A specialist call changed state (vision, summary, embeddings): the specialist monitor. */
  | { type: "specialist"; job: SpecialistJob }
  | { type: "dev.status"; status: DevStatus }
  /** A cognitive cycle finished (a job reflected, or Alpha slept): how it feels now. */
  | { type: "alpha.mind"; sessionId: string; feeling: string | null; valence?: number | null; arousal?: number | null; surprise?: number; rpe?: number; outcome: string }
  | { type: "settings.changed"; key: string; value: SettingValue }
  | { type: "notify"; sessionId: string; title: string; body: string; askId?: string; screenshot?: boolean; camera?: boolean; pictureId?: string;
      /** Which "Tell me when" row it belongs to. */
      kind?: "needsMe" | "jobDone" | "testFails" | "toolReview" | "surprise" | "morning" | "update" };
