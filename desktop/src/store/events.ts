import type { AppEvent } from "@/contract/events";
import { useInbox } from "./inbox";
import { useSessions } from "./sessions";
import { useSettings } from "./settings";
import { useTasks } from "./tasks";

/** Every backend event goes through here, to each store that cares about it. */
export function applyEvent(e: AppEvent) {
  useSessions.getState().apply(e);
  useTasks.getState().apply(e);
  useSettings.getState().apply(e);
  useInbox.getState().apply(e);
}
