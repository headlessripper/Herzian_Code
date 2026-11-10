import type { AppEvent } from "@/contract/events";
import { useSessions } from "./sessions";
import { useTasks } from "./tasks";

/** Every backend event goes through here, to each store that cares about it. */
export function applyEvent(e: AppEvent) {
  useSessions.getState().apply(e);
  useTasks.getState().apply(e);
}
