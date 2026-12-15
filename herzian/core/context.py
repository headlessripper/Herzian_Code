"""Keeping the cortex's context small, without a model call.

The cortex is stateless: every step resends the whole conversation, so a file read at step 2 is paid for again at
steps 3, 4, 5... Alpha's own memory is not stateless, so it keeps the full text and the conversation keeps a stub:

- Every tool result is saved (to disk, per session) under an id. Older results than the last KEEP are replaced in
  the conversation by a stub naming the id; `recall_output(id)` brings the full text back when it is needed.
- Big arguments of past writes (a whole file Alpha wrote) shrink to "[N chars written to path]".
- When the conversation still nears the window, it compacts: the middle is replaced by a progress note Alpha writes
  from its own record of what it did (no model call), and saved whole so it can be recalled.

Token counts are estimated from characters, calibrated against the prompt tokens the server reports.

The fit is guaranteed (`fit` ends with `ensure_fit`): whatever arrived (a huge pasted message, an objective that
carried a long attachment, a big system prompt), the largest messages are saved whole and cut to a stub, the middle
is compacted ever harder, and the window always keeps REPLY_FLOOR free. Levels of what is kept (Context Intelligence):
L0 every original (tool results, cut messages, compacted conversation) in the store, recallable by id; L1 artifact
outlines and summaries (artifacts.py); L2 the task's progress note and summary written at each compaction, which
`on_compact` also hands to long-term memory; L3/L4 project and cross-session memory (memory_runtime.py)."""
from __future__ import annotations

import json
import os
import re
from typing import Callable

from Core.config import setting

KEEP_RESULTS = setting("HERZIAN_KEEP_TOOL_RESULTS", 4, "Newest tool results kept whole in the conversation; older ones become stubs.")
STUB_CHARS = setting("HERZIAN_STUB_CHARS", 400, "Characters of an old tool result left in its stub.")
ARG_CHARS = setting("HERZIAN_OLD_ARG_CHARS", 400, "Past this, a big argument of an old write shrinks to a note.")
COMPACT_AT = setting("HERZIAN_COMPACT_AT", 0.7, "Share of the context window at which the conversation compacts.")
COMPACT_TAIL = setting("HERZIAN_COMPACT_TAIL", 8, "Newest messages kept as they are when the conversation compacts.")
REPLY_RESERVE = setting("HERZIAN_REPLY_RESERVE", 8192, "Tokens kept free in the window for the model's reply (at most a third of the window), so a big tool call is never cut off.")
REPLY_FLOOR = setting("HERZIAN_REPLY_FLOOR", 1024, "Fewest tokens a reply is ever given, however full the window.")
CHARS_PER_TOKEN = setting("HERZIAN_CHARS_PER_TOKEN", 3.5, "Starting estimate of characters per token (calibrated as replies come in).")

_STUB = re.compile(r"^\[saved as (o\d+)")


def _chars(m: dict) -> int:
    c = m.get("content")
    n = len(c) if isinstance(c, str) else sum(len(p.get("text", "")) + (1000 if p.get("type") == "image_url" else 0)
                                             for p in (c or []) if isinstance(p, dict))
    for tc in m.get("tool_calls") or []:
        n += len((tc.get("function") or {}).get("arguments") or "") + 40
    return n + 12


def _shrink_args(m: dict) -> bool:
    """Big string arguments of a message's tool calls (a whole file written) become a short note. True if any shrank."""
    shrank = False
    for tc in m.get("tool_calls") or []:
        fn = tc.get("function") or {}
        raw = fn.get("arguments") or ""
        if len(raw) <= int(ARG_CHARS):
            continue
        try:
            a = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(a, dict):
            continue
        for k in ("content", "new", "old", "text", "code", "patch"):
            v = a.get(k)
            if isinstance(v, str) and len(v) > int(ARG_CHARS):
                a[k] = f"[{len(v)} chars{' to ' + str(a['path']) if a.get('path') else ''}; the file holds them now]"
                shrank = True
        fn["arguments"] = json.dumps(a)
    return shrank


class ContextKeeper:
    def __init__(self, window: int, store_dir: str | None = None, emit: Callable[[dict], None] | None = None):
        self.window = max(2048, int(window))
        self.dir = store_dir
        self.mem: dict[str, str] = {}
        self.by_call: dict[str, str] = {}
        self.names: dict[str, str] = {}
        self.cpt = float(CHARS_PER_TOKEN)
        self.compactions = 0
        self.saved_tokens = 0
        self.last_prompt = 0
        self.emit = emit or (lambda d: None)
        self.on_compact = None              # (note text) -> None: the task's progress, kept in long-term memory (L2 -> L3)
        self.forced = 0                     # messages cut by ensure_fit
        if store_dir:
            os.makedirs(store_dir, exist_ok=True)
        self._n = len(os.listdir(store_dir)) if store_dir else 0

    # ---- the store ------------------------------------------------------------------------------
    def stash(self, call_id: str, label: str, text: str) -> str:
        self._n += 1
        oid = f"o{self._n}"
        self.by_call[call_id] = oid
        self.names[oid] = label
        if self.dir:
            try:
                with open(os.path.join(self.dir, oid + ".txt"), "w", encoding="utf-8", newline="\n") as f:
                    f.write(text)
            except OSError:
                self.mem[oid] = text
        else:
            self.mem[oid] = text
        return oid

    def recall(self, oid: str) -> str:
        oid = (oid or "").strip()
        if oid in self.mem:
            return self.mem[oid]
        if self.dir:
            p = os.path.join(self.dir, os.path.basename(oid) + ".txt")
            if os.path.isfile(p):
                return open(p, encoding="utf-8", errors="replace").read()
        return f"error: nothing saved as {oid}"

    # ---- measuring ------------------------------------------------------------------------------
    def estimate(self, msgs: list[dict]) -> int:
        return int(sum(_chars(m) for m in msgs) / self.cpt)

    def calibrate(self, msgs: list[dict], prompt_tokens: int) -> None:
        if prompt_tokens > 200:
            chars = sum(_chars(m) for m in msgs)
            self.cpt = max(1.5, min(6.0, 0.5 * self.cpt + 0.5 * chars / prompt_tokens))
            self.last_prompt = prompt_tokens

    def reserve(self) -> int:
        """Room kept for the reply: REPLY_RESERVE, but never more than a third of a small window."""
        return max(256, min(int(REPLY_RESERVE), self.window // 3))

    def reply_budget(self, msgs: list[dict], want: int) -> int:
        """All the room the window has free, up to `want` (0: up to REPLY_CAP)."""
        if not want or int(want) <= 0:
            from ..instruments.cortex import REPLY_CAP
            want = int(REPLY_CAP)
        free = self.window - self.estimate(msgs) - 64
        # Never ask for more than the window has left: a request past it fails at the provider. When even
        # REPLY_FLOOR does not fit, the caller compacts first (cramped()).
        return max(1, min(int(want), free))

    def cramped(self, msgs: list[dict]) -> bool:
        """Too little room left for even the smallest useful reply: compact before calling the model."""
        return self.window - self.estimate(msgs) - 64 < int(REPLY_FLOOR)

    def state(self, msgs: list[dict]) -> dict:
        used = self.estimate(msgs)
        return {"used": used, "window": self.window, "compactions": self.compactions, "saved": self.saved_tokens}

    # ---- shrinking --------------------------------------------------------------------------------
    def shrink(self, msgs: list[dict]) -> None:
        """Old tool results to stubs; old big write arguments to notes."""
        before = sum(_chars(m) for m in msgs)
        tools = [i for i, m in enumerate(msgs) if m.get("role") == "tool"]
        for i in tools[:-int(KEEP_RESULTS)] if len(tools) > int(KEEP_RESULTS) else []:
            m = msgs[i]
            c = m.get("content")
            if not isinstance(c, str) or len(c) <= int(STUB_CHARS) + 80 or _STUB.match(c):
                continue
            oid = self.by_call.get(m.get("tool_call_id", ""), "")
            if not oid:
                oid = self.stash(m.get("tool_call_id", "") or f"x{i}", "tool result", c)
            label = self.names.get(oid, "tool result")
            m["content"] = (f"[saved as {oid}: {label}, {len(c)} chars; call recall_output with id {oid} to read it "
                            f"all again]\n{c[:int(STUB_CHARS)]}…")
        assistants = [i for i, m in enumerate(msgs) if m.get("role") == "assistant" and m.get("tool_calls")]
        for i in assistants[:-2] if len(assistants) > 2 else []:
            _shrink_args(msgs[i])
        self.saved_tokens += max(0, int((before - sum(_chars(m) for m in msgs)) / self.cpt))

    def needs_compact(self, msgs: list[dict]) -> bool:
        return self.estimate(msgs) + self.reserve() > float(COMPACT_AT) * self.window

    def compact(self, msgs: list[dict], progress: str, tail: int | None = None) -> bool:
        """Replace the middle of the conversation with a progress note. msgs[0] (system) and msgs[1] (the
        objective) stay; the newest COMPACT_TAIL (or `tail`) messages stay, cut where no tool result is left without its call."""
        tail = int(COMPACT_TAIL if tail is None else tail)
        if len(msgs) <= tail + 3:
            return False
        start = len(msgs) - tail
        while start < len(msgs) and msgs[start].get("role") == "tool":
            start += 1
        if start >= len(msgs) or start <= 2:
            return False
        middle = msgs[2:start]
        before = sum(_chars(m) for m in middle)
        oid = self.stash(f"compact{self.compactions}", "the conversation before compaction",
                         "\n\n".join(f"[{m.get('role')}] " + (m.get("content") if isinstance(m.get("content"), str) else "(parts)")
                                     + "".join(f"\n-> {tc['function']['name']}({tc['function'].get('arguments', '')[:300]})"
                                               for tc in m.get("tool_calls") or [])
                                     for m in middle))
        summary = None
        if getattr(self, "summarize", None) is not None:      # a specialist's summary of what is compacted away
            try:
                summary = self.summarize(self.recall(oid))
            except Exception:
                summary = None
        if summary:
            progress = progress + chr(10) + chr(10) + "Summary of the earlier work (by a specialist model):" + chr(10) + summary
        note = {"role": "user", "content": (
            f"(Context compacted to stay inside the window. What happened so far, from Alpha's own record; the "
            f"full earlier conversation is saved as {oid} — recall_output({oid}) — and every tool result keeps "
            f"its id.)\n{progress}\nContinue from here.")}
        msgs[2:start] = [note]
        if self.on_compact is not None:
            try:
                self.on_compact(progress)
            except Exception:
                pass
        self.compactions += 1
        self.saved_tokens += max(0, int((before - _chars(note)) / self.cpt))
        self.emit({"compacted": self.compactions})
        return True

    def _over(self, msgs: list[dict]) -> bool:
        return self.estimate(msgs) + int(REPLY_FLOOR) + 64 > self.window

    def _cut(self, m: dict, keep: int, label: str) -> bool:
        """Save a message whole and leave its head with the id it can be read back by."""
        c = m.get("content")
        if isinstance(c, list):
            text = "\n".join(p.get("text", "") for p in c if isinstance(p, dict) and p.get("type") == "text")
            imgs = sum(1 for p in c if isinstance(p, dict) and p.get("type") == "image_url")
        else:
            text, imgs = (c or ""), 0
        if len(text) <= keep + 200 and not imgs:
            return False
        oid = self.stash(m.get("tool_call_id") or f"cut{self.forced}", label, text)
        self.forced += 1
        note = (f"[saved as {oid}: {label}, {len(text):,} chars, cut to fit the context window; call recall_output "
                f"with id {oid} to read it in full]" + (f" ({imgs} image(s) dropped)" if imgs else "") + "\n")
        m["content"] = note + text[:keep] + ("…" if len(text) > keep else "")
        return True

    def ensure_fit(self, msgs: list[dict], progress: Callable[[], str] | None = None) -> None:
        """Guarantee: after this the conversation plus REPLY_FLOOR fits the window. Largest messages first are saved
        and cut, then the middle is compacted with ever smaller tails, then the system prompt's tail is saved."""
        for _ in range(64):
            if not self._over(msgs):
                return
            order = sorted(range(1, len(msgs)), key=lambda i: -_chars(msgs[i]))
            done = False
            for i in order[:3]:
                m = msgs[i]
                keep = 1500 if m.get("role") == "tool" else 3000
                if m.get("tool_calls") and _shrink_args(m):      # a whole file passed to a tool: the file holds it
                    done = True
                    break
                if _chars(m) > keep + 400 and self._cut(m, keep, f"{m.get('role')} message"):
                    done = True
                    break
            if done:
                continue
            for tail in (4, 2, 1):
                if self.compact(msgs, progress() if progress else "(progress not recorded)", tail):
                    done = True
                    break
            if done:
                continue
            sys0 = msgs[0] if msgs and msgs[0].get("role") == "system" else None
            if sys0 is not None and self._cut(sys0, max(1500, int(self.window * self.cpt * 0.15)), "system prompt"):
                continue
            for m in msgs[1:]:                                # last resort: every message to a short stub
                if self._cut(m, 400, f"{m.get('role')} message"):
                    done = True
            if not done:
                return

    def fit(self, msgs: list[dict], progress: Callable[[], str]) -> None:
        """Everything before a cortex call: shrink, and compact if still near the window."""
        self.shrink(msgs)
        if self.needs_compact(msgs):
            self.compact(msgs, progress())
        if self.estimate(msgs) + self.reserve() > self.window:     # one huge newest result: cut it hard
            for m in reversed(msgs):
                c = m.get("content")
                if m.get("role") == "tool" and isinstance(c, str) and len(c) > 2000:
                    oid = self.by_call.get(m.get("tool_call_id", "")) or self.stash(m.get("tool_call_id", ""), "tool result", c)
                    m["content"] = f"[saved as {oid}; too big for the window — read it in parts]\n{c[:1500]}…"
                    if self.estimate(msgs) + self.reserve() <= self.window:
                        break
        self.ensure_fit(msgs, progress)
