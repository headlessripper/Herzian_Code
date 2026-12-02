"""Long sessions (spec P2): a job's working state survives a restart, a pause, a full context and a model change.

    checkpoint   every few steps (and whenever the job stops short of done) the job's conversation is written
                 to disk in a portable form: OpenAI-style messages with images replaced by a note, oversized
                 tool output cut, tool calls kept paired with their results.
    resume       the next run of the same session (a message after a pause, after Herzian restarted, or with a
                 different model) continues from that conversation instead of starting over from a summary.
                 The new run's system prompt is rebuilt fresh; a note says why it resumed, which model began
                 it and which actions the journal shows as unconfirmed, so nothing is repeated blindly.
    rollover     a job whose context has been compacted many times starts a fresh context: its system prompt,
                 the objective, and a progress note (Alpha's record plus a specialist summary). The full
                 earlier conversation stays on disk as the checkpoint before the rollover.
"""
from __future__ import annotations

import json
import os
import time

from Core.config import setting

CHECKPOINT_EVERY = setting("HERZIAN_CHECKPOINT_EVERY", 3, "Model steps between a job's checkpoints.")
CHECKPOINT_TOOL_CHARS = setting("HERZIAN_CHECKPOINT_TOOL_CHARS", 6000, "Longest tool result kept in a checkpoint (the rest is cut).")
CHECKPOINT_MAX_MESSAGES = setting("HERZIAN_CHECKPOINT_MAX_MESSAGES", 400, "Most messages a checkpoint keeps (the newest).")
ROLLOVER_AFTER = setting("HERZIAN_ROLLOVER_AFTER", 3, "Compactions after which a job rolls over to a fresh context.")
CHECKPOINT_TTL_DAYS = setting("HERZIAN_CHECKPOINT_TTL_DAYS", 14.0, "Days a checkpoint can still be resumed from.")


def _portable_content(content):
    if isinstance(content, list):          # text + image parts: images do not travel (size, other models)
        out = []
        for p in content:
            if isinstance(p, dict) and p.get("type") == "text":
                out.append(p.get("text", ""))
            elif isinstance(p, dict):
                out.append("[an image was shown here]")
        return "\n".join(out)
    return content if isinstance(content, str) else ("" if content is None else str(content))


def portable(msgs: list[dict]) -> list[dict]:
    """Messages any OpenAI-compatible model can continue from."""
    out = []
    for m in msgs:
        role = m.get("role")
        if role not in ("system", "user", "assistant", "tool"):
            continue
        c = _portable_content(m.get("content"))
        if role == "tool" and len(c) > int(CHECKPOINT_TOOL_CHARS):
            c = c[:int(CHECKPOINT_TOOL_CHARS)] + f"\n[... cut in the checkpoint: {len(c) - int(CHECKPOINT_TOOL_CHARS)} more characters]"
        n = {"role": role, "content": c}
        if role == "assistant" and m.get("tool_calls"):
            n["tool_calls"] = m["tool_calls"]
        if role == "tool":
            n["tool_call_id"] = m.get("tool_call_id", "")
        out.append(n)
    return trim(out, int(CHECKPOINT_MAX_MESSAGES))


def trim(msgs: list[dict], limit: int) -> list[dict]:
    """The system message and the newest messages, cut where no tool result is left without its call."""
    if len(msgs) <= limit:
        return msgs
    head = [m for m in msgs[:1] if m["role"] == "system"]
    tail = msgs[len(msgs) - (limit - len(head)):]
    while tail and tail[0]["role"] == "tool":
        tail = tail[1:]
    return head + tail


class Checkpoints:
    """One file per session under the app's home."""

    def __init__(self, folder: str):
        self.folder = folder

    def _path(self, sid: str) -> str:
        return os.path.join(self.folder, f"{sid}.json")

    def save(self, sid: str, data: dict) -> None:
        os.makedirs(self.folder, exist_ok=True)
        data = {**data, "messages": portable(data.get("messages") or []), "at": time.time()}
        tmp = self._path(sid) + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(data, f)
        os.replace(tmp, self._path(sid))

    def load(self, sid: str) -> dict | None:
        try:
            with open(self._path(sid), encoding="utf-8") as f:
                data = json.load(f)
        except (OSError, ValueError):
            return None
        if time.time() - float(data.get("at", 0)) > float(CHECKPOINT_TTL_DAYS) * 86400:
            return None
        return data if data.get("messages") else None

    def clear(self, sid: str) -> None:
        try:
            os.remove(self._path(sid))
        except OSError:
            pass


def resume_messages(cp: dict, system: str, model_id: str, why: str, unconfirmed: list[str] | None = None) -> list[dict]:
    """The conversation to continue from: a fresh system prompt, the saved conversation, and a note."""
    rest = [m for m in cp.get("messages", []) if m["role"] != "system"]
    while rest and rest[0]["role"] == "tool":
        rest = rest[1:]
    started = cp.get("model") or "another model"
    note = [f"(Resumed this job {why}, from step {cp.get('steps', 0)}.)"]
    if started != model_id:
        note.append(f"It was begun by {started}; you are {model_id} and continue it from here. Its tool calls above are yours to build on.")
    if unconfirmed:
        note.append("These actions started and were never confirmed: " + "; ".join(unconfirmed[:8]) +
                    ". Check the files before repeating any of them.")
    note.append("Files may have changed since: re-read anything before you edit it.")
    msgs = [{"role": "system", "content": system}, *rest]
    if msgs[-1]["role"] == "assistant" and msgs[-1].get("tool_calls"):      # calls cut off by the stop: no results
        msgs[-1] = {"role": "assistant", "content": msgs[-1].get("content") or ""}
    msgs.append({"role": "user", "content": "\n".join(note)})
    return msgs


def rollover_messages(msgs: list[dict], objective: str, progress: str, summary: str | None, n: int) -> list[dict]:
    """A fresh context for a job that has outgrown its window many times."""
    body = [f"(Fresh context #{n}: this job's conversation grew past the window again and again, so it continues "
            "in a new one. The objective is above; what has happened so far:)", progress.strip()]
    if summary:
        body += ["Summary of the work so far:", summary.strip()]
    body.append("Continue the work from here. Re-read files before editing them.")
    return [msgs[0], {"role": "user", "content": objective}, {"role": "user", "content": "\n\n".join(b for b in body if b)}]
