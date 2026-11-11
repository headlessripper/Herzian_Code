import type { Session } from "@/contract/types";

/** A finished run whose checks (the tests) last failed. Its changes are not offered for landing. */
export const testsRed = (s: Session) => s.mission.criteria.some(c => c.last === "fail");
/** Whether "Put on the ground" is offered: the run finished and none of its checks is red. */
export const canLand = (s: Session) => (s.summary.status === "review" || s.summary.status === "done") && !testsRed(s);
export const RED_NOTE = "The tests are failing, so these changes aren't ready to put on the ground. Ask Alpha to keep working.";
