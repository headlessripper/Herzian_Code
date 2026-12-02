import type { Session } from "@/contract/types";

/** One surface, two layouts: Work (mission, dock, changes) once a job runs or the person pins Work; Chat otherwise. */
export function isWork(s: Session): boolean {
  const style = s.style ?? "auto";
  if (style !== "auto") return style === "work";
  const mode = s.mission.route && "mode" in s.mission.route ? s.mission.route.mode : undefined;
  return s.worked !== false || mode === "execute";
}
