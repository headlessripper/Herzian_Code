import { useEffect, useRef } from "react";
import { useBackend } from "@/rpc/BackendProvider";
import { useSessions } from "@/store/sessions";
import { useSettings } from "@/store/settings";
import { backToListening, noteSaying, speak, useVoice } from "@/store/voice";

/** Where a streamed reply can be cut and read so far: after a finished sentence (or a paragraph), never inside a
 * code block. -1 when no such place yet. */
export function sentenceEnd(text: string, from: number): number {
  const re = /[.!?…]["')\]]?(?=\s)|\n\n/g;
  re.lastIndex = from;
  let at = -1, m: RegExpExecArray | null;
  while ((m = re.exec(text))) {
    const end = m.index + m[0].length;
    if (((text.slice(0, end).match(/```/g) ?? []).length % 2) === 0) at = end;
  }
  return at;
}

/** Reads a session's replies aloud as they are written, in voice mode or with Settings > Voice > Read replies aloud:
 * each sentence is spoken as soon as it is complete, the rest when the reply lands. History is never read. */
export function useVoiceReplies(sessionId: string | undefined): void {
  const c = useBackend();
  const seen = useRef<Set<string> | null>(null);
  const spoken = useRef({ text: "", upto: 0 });

  useEffect(() => {
    if (!sessionId) return;
    const on = () => useVoice.getState().sessionId === sessionId || useSettings.getState().values["voice.autoRead"] === true;
    seen.current = new Set((useSessions.getState().open[sessionId]?.turns ?? []).map(t => t.id));
    spoken.current = { text: "", upto: 0 };

    return useSessions.subscribe((s, prev) => {
      const live = s.live[sessionId];
      if (live !== prev.live[sessionId] && live && on()) {
        const sp = spoken.current;
        if (live.text.length < sp.upto || !live.text.startsWith(sp.text.slice(0, sp.upto))) spoken.current = { text: live.text, upto: 0 };
        const cur = spoken.current;
        const end = sentenceEnd(live.text, cur.upto);
        if (end > cur.upto) {
          void speak(c, live.text.slice(cur.upto, end), { queue: true });
          spoken.current = { text: live.text, upto: end };
          noteSaying(live.text.slice(0, end));
        } else cur.text = live.text;
      }
      const turns = s.open[sessionId]?.turns;
      if (!turns || turns === prev.open[sessionId]?.turns) return;
      const known = seen.current ?? new Set<string>();
      for (const t of turns) {
        if (known.has(t.id)) continue;
        known.add(t.id);
        if (t.kind !== "alpha" || !on()) continue;
        const sp = spoken.current;
        const said = sp.upto > 0 && t.text.startsWith(sp.text.slice(0, sp.upto)) ? sp.upto : 0;
        const rest = t.text.slice(said);
        spoken.current = { text: "", upto: 0 };
        if (rest.trim()) {
          void speak(c, rest, { queue: true });
          noteSaying(t.text);
        }
      }
      seen.current = known;
      if (s.open[sessionId]?.summary.status !== "running") setTimeout(backToListening, 400);
    });
  }, [c, sessionId]);
}
