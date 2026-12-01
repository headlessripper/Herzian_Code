import { useCallback, useEffect, useRef, useState } from "react";
import { Icon } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";
import { readFile, rememberAttachment } from "@/session/Attachments";
import { useUi } from "@/store/ui";

/**
 * A photo from the PC's camera, for a model that can see: a live preview, a camera picker, Take photo, then Retake or
 * Send. Sent alone it is attached to the composer; when Alpha asked for it (ask_for_picture), it goes straight back to
 * that ask. The camera is on only while this is open.
 */
export function CameraOverlay() {
  const c = useBackend();
  const ask = useUi(s => s.shotAsk);
  const setUi = useUi(s => s.set);
  const video = useRef<HTMLVideoElement>(null);
  const [cams, setCams] = useState<MediaDeviceInfo[]>([]);
  const [cam, setCam] = useState("");
  const [shot, setShot] = useState<Blob | null>(null);
  const [preview, setPreview] = useState("");
  const [note, setNote] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const close = useCallback((answered = false) => {
    if (ask?.pictureId && !answered) void c.call("picture.give", { sessionId: ask.sessionId, id: ask.pictureId, path: "" }).catch(() => {});
    setUi({ overlay: null, shotAsk: null });
  }, [ask, c, setUi]);

  useEffect(() => {
    const esc = (e: KeyboardEvent) => { if (e.key === "Escape") close(); };
    window.addEventListener("keydown", esc);
    return () => window.removeEventListener("keydown", esc);
  }, [close]);

  // The stream for the chosen camera; stopped when the camera changes or the overlay closes.
  useEffect(() => {
    const media = navigator.mediaDevices;
    if (!media?.getUserMedia) { setNote("This window has no camera access."); return; }
    let live = true, stream: MediaStream | null = null;
    media.getUserMedia({ video: cam ? { deviceId: { exact: cam } } : { width: { ideal: 1920 }, height: { ideal: 1080 } }, audio: false })
      .then(async s => {
        if (!live) { s.getTracks().forEach(t => t.stop()); return; }
        stream = s;
        if (video.current) { video.current.srcObject = s; void video.current.play().catch(() => {}); }
        const all = (await media.enumerateDevices()).filter(d => d.kind === "videoinput");
        if (live) setCams(all);
        setNote(null);
      })
      .catch(e => { if (live) setNote(e?.name === "NotAllowedError" ? "Camera access was refused. Allow it for Herzian Code in Windows Settings > Privacy > Camera." : e?.name === "NotFoundError" ? "No camera found on this PC." : `Could not open the camera: ${String(e?.message ?? e)}`); });
    return () => { live = false; stream?.getTracks().forEach(t => t.stop()); };
  }, [cam]);

  useEffect(() => () => { if (preview) URL.revokeObjectURL?.(preview); }, [preview]);

  const take = async () => {
    const v = video.current;
    if (!v || !v.videoWidth) { setNote("The camera is still starting."); return; }
    const cv = document.createElement("canvas");
    cv.width = v.videoWidth; cv.height = v.videoHeight;
    cv.getContext("2d")!.drawImage(v, 0, 0);
    const blob = await new Promise<Blob | null>(r => cv.toBlob(r, "image/png"));
    if (!blob) { setNote("Could not take the photo."); return; }
    setShot(blob); setPreview(URL.createObjectURL(blob));
  };

  const send = async () => {
    if (!shot) return;
    setBusy(true);
    try {
      const info = await c.call("attachments.put", { name: `camera-${Date.now()}.png`, data: await readFile(shot) });
      rememberAttachment(info);
      if (ask?.pictureId) {
        await c.call("picture.give", { sessionId: ask.sessionId, id: ask.pictureId, path: info.path });
        close(true);
        return;
      }
      setUi({ attachments: [...useUi.getState().attachments, info.path], overlay: null, shotAsk: null });
    } catch (e) {
      setNote(`Could not send the photo: ${e instanceof Error ? e.message : String(e)}`); setBusy(false);
    }
  };

  return (
    <div className="cam-overlay" role="dialog" aria-label="Camera" aria-modal="true">
      <div className="cam-card">
        <div className="cam-head row">
          <Icon name="webcam" size={16} />
          <b>{ask ? "Alpha asked for a photo" : "Take a photo"}</b>
          <span className="grow" />
          {cams.length > 1 && (
            <select className="field sm" aria-label="Camera" value={cam} onChange={e => { setShot(null); setCam(e.target.value); }}>
              <option value="">Default camera</option>
              {cams.map((d, i) => <option key={d.deviceId || i} value={d.deviceId}>{d.label || `Camera ${i + 1}`}</option>)}
            </select>
          )}
          <button type="button" className="ib sm" aria-label="Close camera" onClick={() => close()}><Icon name="x" size={14} /></button>
        </div>
        {ask && <div className="cam-ask">{ask.text}</div>}
        <div className="cam-stage">
          <video ref={video} muted playsInline aria-label="Camera preview" style={shot ? { display: "none" } : undefined} />
          {shot && preview && <img src={preview} alt="The photo" />}
          {note && <div className="cam-note" role="status">{note}</div>}
        </div>
        <div className="cam-foot row">
          {ask && <button type="button" className="btn ghost" onClick={() => close()}>Don&rsquo;t send</button>}
          <span className="grow" />
          {shot
            ? <><button type="button" className="btn" onClick={() => { setShot(null); }}>Retake</button>
                <button type="button" className="btn pri" disabled={busy} onClick={() => void send()}>{ask ? "Send to Alpha" : "Attach"}</button></>
            : <button type="button" className="btn pri" disabled={!!note} onClick={() => void take()}><Icon name="camera" size={15} /> Take photo</button>}
        </div>
      </div>
    </div>
  );
}
