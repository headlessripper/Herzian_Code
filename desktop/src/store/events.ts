import type { AppEvent } from "@/contract/events";
import { useSessions } from "./sessions";

/** Every backend event goes through here, to each store that cares about it. */
export function applyEvent(e: AppEvent) {
  useSessions.getState().apply(e);
}
