import { clearPersisted } from "@/lib/persist";
import { resetAnswers } from "@/session/answer";
import { useLocalDownloads } from "./downloads";
import { useInbox } from "./inbox";
import { initialSessions, useSessions } from "./sessions";
import { resetSettings } from "./settings";
import { initialTasks, useTasks } from "./tasks";
import { initialUi, useUi } from "./ui";

/** Puts every store back to its first state (tests; a new backend). */
export function resetStores() {
  clearPersisted();
  useSessions.setState({ ...initialSessions });
  useUi.setState({ ...initialUi });
  useTasks.setState({ ...initialTasks });
  resetSettings();
  resetAnswers();
  useLocalDownloads.setState({ byId: {} });
  useInbox.setState({ items: [] });
}
