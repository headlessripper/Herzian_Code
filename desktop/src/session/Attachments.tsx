import { useEffect, useState } from "react";
import { create } from "zustand";
import type { AttachmentInfo } from "@/contract/types";
import { Icon, type IconName } from "@/lib/icons";
import { useBackend } from "@/rpc/BackendProvider";

/** What is known about each attached path (its kind, size and a thumbnail), shared by the composer and the conversation. */
const useInfo = create<{ byPath: Record<string, AttachmentInfo>; put(list: AttachmentInfo[]): void }>((set, get) => ({
  byPath: {},
  put: list => set({ byPath: { ...get().byPath, ...Object.fromEntries(list.map(i => [i.path, i])) } }),
}));
export const rememberAttachment = (i: AttachmentInfo) => useInfo.getState().put([i]);

export const baseName = (p: string) => p.split(/[\\/]/).filter(Boolean).pop() ?? p;
const ICON: Record<AttachmentInfo["kind"], IconName> = { image: "image", pdf: "doc", document: "doc", text: "file", folder: "folder", file: "file", missing: "alert" };
export const sizeText = (n: number) => (n >= 1e9 ? `${(n / 1e9).toFixed(1)} GB` : n >= 1e6 ? `${(n / 1e6).toFixed(1)} MB` : n >= 1e3 ? `${Math.round(n / 1e3)} KB` : `${n} B`);

/** Info for these paths, asked for once each. */
export function useAttachmentInfo(paths: string[]): Record<string, AttachmentInfo> {
  const c = useBackend();
  const byPath = useInfo(s => s.byPath);
  const [asked] = useState(() => new Set<string>());
  const missing = paths.filter(p => !byPath[p] && !asked.has(p));
  const key = missing.join("\n");
  useEffect(() => {
    if (!missing.length) return;
    missing.forEach(p => asked.add(p));
    void c.call("attachments.info", { paths: missing }).then(list => useInfo.getState().put(list)).catch(() => {});
  }, [c, key]);   // eslint-disable-line react-hooks/exhaustive-deps
  return byPath;
}

/** One attachment: a thumbnail for an image, else its kind's icon, with its name and size. */
export function AttachmentChip({ path, info, onRemove }: { path: string; info?: AttachmentInfo; onRemove?: () => void }) {
  const name = info?.name ?? baseName(path);
  const kind = info?.kind ?? "file";
  return (
    <span className={`att${kind === "missing" ? " gone" : ""}`} title={path}>
      {info?.thumb ? <img className="att-thumb" src={info.thumb} alt="" /> : <span className={`att-ic k-${kind}`}><Icon name={ICON[kind]} size={15} /></span>}
      <span className="att-txt">
        <span className="att-name">{name}</span>
        <span className="att-meta">{kind === "missing" ? "not found" : kind === "folder" ? "folder" : `${kind === "file" ? (name.split(".").pop() ?? "file").toUpperCase() : kind.toUpperCase()}${info?.size ? ` · ${sizeText(info.size)}` : ""}`}</span>
      </span>
      {onRemove && <button type="button" className="chip-x" aria-label={`Remove ${name}`} onClick={onRemove}><Icon name="x" size={12} /></button>}
    </span>
  );
}

/** The attachments a message carried, as chips. */
export function AttachmentList({ paths, onRemove, label = "Attachments" }: { paths: string[]; onRemove?: (p: string) => void; label?: string }) {
  const info = useAttachmentInfo(paths);
  if (!paths.length) return null;
  return (
    <div className="att-list" role="list" aria-label={label}>
      {paths.map(p => <span role="listitem" key={p}><AttachmentChip path={p} info={info[p]} onRemove={onRemove ? () => onRemove(p) : undefined} /></span>)}
    </div>
  );
}

/** A browser File, read as a data: URL for attachments.put. */
export const readFile = (f: Blob) => new Promise<string>((ok, bad) => {
  const r = new FileReader();
  r.onload = () => ok(String(r.result));
  r.onerror = () => bad(r.error ?? new Error("could not read the file"));
  r.readAsDataURL(f);
});
