import { TopBar } from "@/shell/TopBar";
import { useSessions } from "@/store/sessions";

export function SessionView({ id }: { id: string }) {
  const s = useSessions(st => st.open[id]);
  if (!s) return <div className="placeholder">Opening the session&hellip;</div>;
  return (
    <>
      <TopBar session={s} />
      <main className="col" style={{ flex: 1, minHeight: 0 }} />
    </>
  );
}
