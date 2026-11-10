import type { AgentGraph, BgTask, Download, Mission, RecordEntry, SessionSummary, SettingValue, SideMessage, Turn } from "./types";

/** Server -> client notifications: {"jsonrpc":"2.0","method":"event","params":AppEvent}. */
export type AppEvent =
  | { type: "session.summary"; summary: SessionSummary }
  | { type: "mission"; sessionId: string; mission: Mission }
  | { type: "turn"; sessionId: string; turn: Turn } // appends, or replaces the turn with the same id
  | { type: "record"; sessionId: string; entry: RecordEntry }
  | { type: "agents"; sessionId: string; graph: AgentGraph }
  | { type: "memory.recalled"; sessionId: string; nodeIds: string[] }
  | { type: "task"; task: BgTask } // replaces the task with the same id; `tail` is its latest output
  | { type: "sidechat"; sessionId: string; message: SideMessage } // appends to the side thread
  | { type: "download"; download: Download }
  | { type: "terminal.command"; sessionId: string; command: string; cwd: string }
  | { type: "changes"; sessionId: string }
  | { type: "settings.changed"; key: string; value: SettingValue }
  | { type: "notify"; sessionId: string; title: string; body: string; askId?: string; screenshot?: boolean };
