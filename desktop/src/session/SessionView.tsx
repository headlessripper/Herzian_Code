import { useState } from "react";
import { Icon } from "@/lib/icons";
import { Dock } from "@/panes/Dock";
import { Confirm } from "@/overlays/Confirm";
import { useBackend } from "@/rpc/BackendProvider";
import { TopBar } from "@/shell/TopBar";
import { useSessions } from "@/store/sessions";
import { useUi } from "@/store/ui";
import { Composer } from "./Composer";
import { Conversation } from "./Conversation";
import { JobRecord } from "./JobRecord";
import { MissionBar } from "./MissionBar";
import { canLand, RED_NOTE, testsRed } from "./landing";
import { isWork } from "./style";
import { useVoiceReplies } from "@/voice/useVoiceReplies";
import { pickFolder } from "@/native/tauri";

export function SessionView({ id }: { id: string }) {
  const c = useBackend();
  const s = useSessions(st => st.open[id]);
  const setUi = useUi(st => st.set);
  useVoiceReplies(id);                     // replies read aloud: in voice mode, or with Read replies aloud on
  const dockMax = useUi(st => st.dockMax);
  const [record, setRecord] = useState(false);
  const [landing, setLanding] = useState(false);
  const [scrolled, setScrolled] = useState(false);              // the chat is scrolled: the mission folds to one line
  const [folded, setFolded] = useState<boolean | null>(null);   // folded or unfolded by hand overrides the scroll
  const [folderErr, setFolderErr] = useState<string | null>(null);
  if (!s) return <div className="placeholder">Opening the session&hellip;</div>;
  const chooseFolder = async () => {
    setFolderErr(null);
    const p = await pickFolder();
    if (!p) return;
    try { await c.call("session.setProject", { id, project: p }); }
    catch (e) { setFolderErr(e instanceof Error ? e.message : String(e)); }
  };
  const done = s.summary.status === "review" || s.summary.status === "done";
  const work = isWork(s);

  const land = async () => {
    setLanding(false);
    await c.call("changes.land", { sessionId: id });
  };

  const red = testsRed(s);
  const doneActions = done ? (
    <div className="row wrap">
      {red && <p className="muted" role="status" style={{ flexBasis: "100%", margin: 0 }}><Icon name="alert" size={14} style={{ display: "inline", verticalAlign: -2, color: "var(--acc)" }} /> {RED_NOTE}</p>}
      {canLand(s) && <button type="button" className="btn pri" onClick={() => setLanding(true)}><Icon name="check" /> Put on the ground</button>}
      <button type="button" className="btn" onClick={() => setUi({ activePane: "changes" })}><Icon name="pr" size={15} /> Open PR</button>
    </div>
  ) : undefined;

  return (
    <>
      <TopBar session={s} onLand={() => setLanding(true)} />
      <div className="row work" style={{ flex: 1, minHeight: 0, alignItems: "stretch", gap: 0 }}>
        <main className={work ? "col session-main" : "col session-main chat-mode"} aria-label={work ? "Work" : "Chat"}
          style={{ flex: 1, minHeight: 0, position: "relative", display: dockMax && work ? "none" : undefined }}>
          {work && <MissionBar sessionId={id} m={s.mission} done={done} onOpen={() => setRecord(r => !r)}
            compact={folded ?? scrolled} onFold={setFolded} />}
          <Conversation session={s} footer={doneActions} onScrolled={setScrolled} />
          {s.summary.scratch && (
            <div className="row wrap muted" role="note" style={{ gap: 8, fontSize: 12.5, padding: "4px 28px" }}>
              <Icon name="folder" size={14} /> No folder chosen: just talk, or let Herzian make what it needs in a scratch folder.
              <button type="button" className="linkish" onClick={() => void chooseFolder()}>Choose a folder to work in</button>
              {folderErr && <span className="tag r" role="alert" style={{ whiteSpace: "normal" }}>{folderErr}</span>}
            </div>
          )}
          <Composer sessionId={id} mode={s.mode} placeholder={work ? undefined : "Talk with Herzian, ask anything, or ask it to do something"} />
          {record && <JobRecord record={s.record} onClose={() => setRecord(false)} />}
        </main>
        {work && <Dock sessionId={id} />}
      </div>
      {landing && (
        <Confirm title="Put these changes on the ground?" confirmLabel="Put on the ground"
          body={<>Applies the worktree&rsquo;s changes on <span className="mono">{s.branch}</span> to your checkout. Nothing is pushed.</>}
          onCancel={() => setLanding(false)} onConfirm={() => void land()} />
      )}
    </>
  );
}
