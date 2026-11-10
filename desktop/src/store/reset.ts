import { resetAnswers } from "@/session/answer";
import { initialSessions, useSessions } from "./sessions";
import { initialUi, useUi } from "./ui";

/** Puts every store back to its first state (tests; a new backend). */
export function resetStores() {
  useSessions.setState({ ...initialSessions });
  useUi.setState({ ...initialUi });
  resetAnswers();
}
