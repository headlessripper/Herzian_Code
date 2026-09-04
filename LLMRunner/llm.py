"""
LocalLLM loads Alpha.gguf (Meta Llama 3.2 1B Instruct, Q8_0) and runs it
locally via llama-cpp-python. This replaces every cloud LLM call Alpha made to
OpenRouter: no API key, no network, fully local and private.

llama_cpp is imported lazily so the rest of the codebase (and the test suite) can
be developed without the model loaded.
"""

from __future__ import annotations

import json
import re
from typing import Any, Callable

from .config import DEFAULTS, find_model


class LocalLLM:
    def __init__(self, model_path: str | None = None, **overrides: Any):
        from llama_cpp import Llama  # lazy: only needed when actually running

        path = find_model(model_path)
        if path is None:
            raise FileNotFoundError(
                "Alpha.gguf not found. Put it in the project folder or set ALPHA_GGUF."
            )
        self.model_path = path
        cfg = {**DEFAULTS, **overrides}
        self._llm = Llama(
            model_path=path,
            n_ctx=cfg["n_ctx"],
            n_threads=cfg["n_threads"],
            n_gpu_layers=cfg["n_gpu_layers"],
            chat_format=cfg["chat_format"],
            verbose=cfg["verbose"],
        )

    # ---- core generation --------------------------------------------------
    def chat(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = 256,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        repeat_penalty: float = 1.15,
        top_p: float = 0.9,
        top_k: int = 40,
    ) -> str:
        """Chat completion. `messages` is [{'role','content'}, ...].
        Returns the assistant text (the same field Alpha read from OpenRouter:
        choices[0].message.content). The sampling defaults (repeat_penalty/top_p/top_k)
        curb the verbatim repetition observed from the small local chat model."""
        out = self._llm.create_chat_completion(
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            stop=stop or [],
            repeat_penalty=repeat_penalty,
            top_p=top_p,
            top_k=top_k,
        )
        return out["choices"][0]["message"]["content"].strip()

    def chat_stream(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = 256,
        temperature: float = 0.2,
        stop: list[str] | None = None,
        repeat_penalty: float = 1.15,
        top_p: float = 0.9,
        top_k: int = 40,
        on_token: Callable[[str], None] | None = None,
    ) -> str:
        """Streaming chat completion. Calls on_token(delta) for each content chunk
        as it is produced, and returns the full assembled reply (the same string
        chat() would have returned)."""
        parts: list[str] = []
        for chunk in self._llm.create_chat_completion(
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            stop=stop or [],
            repeat_penalty=repeat_penalty,
            top_p=top_p,
            top_k=top_k,
            stream=True,
        ):
            delta = (chunk.get("choices") or [{}])[0].get("delta", {}).get("content")
            if delta:
                parts.append(delta)
                if on_token is not None:
                    on_token(delta)
        return "".join(parts).strip()

    def ask(self, prompt: str, system: str | None = None, **kw: Any) -> str:
        """Convenience: single-turn chat from a plain prompt."""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        return self.chat(messages, **kw)

    def ask_stream(
        self,
        prompt: str,
        system: str | None = None,
        on_token: Callable[[str], None] | None = None,
        **kw,
    ) -> str:
        """Convenience: single-turn streaming chat from a plain prompt (mirrors ask())."""
        messages = []
        if system:
            messages.append({"role": "system", "content": system})
        messages.append({"role": "user", "content": prompt})
        return self.chat_stream(messages, on_token=on_token, **kw)

    def json(self, prompt: str, system: str | None = None, **kw: Any) -> Any:
        """Ask for JSON and parse it robustly. Returns the parsed object, or {}
        if nothing parseable came back."""
        sys = (system or "") + (
            "\nRespond with ONLY valid JSON. No prose, no code fences."
        )
        kw.setdefault("temperature", 0.0)
        text = self.ask(prompt, system=sys.strip(), **kw)
        return _extract_json(text)


def budget_messages(messages, max_tokens, chars_per_token=4):
    """Trim a chat-role message list to roughly fit a token budget (approx.
    chars_per_token chars/token). Keeps all system messages and the newest
    history turns, dropping oldest middle history first; a single oversized
    non-system message is hard-clipped rather than dropped outright. System
    content is hard-capped too — if the summed system length alone exceeds the
    budget, the LAST system message (the growable recalled/reasoning context
    note) is clipped so total system length can never exceed the budget on its
    own, preserving the first (persona) system message whole wherever there's
    room for it. Without this, an oversized system prompt sails through
    unclipped — the exact unguarded path that triggers a decode failure
    (D11: llama_decode returned -1). Pure function — importable without
    loading llama-cpp."""
    if not messages:
        return messages
    budget = max_tokens * chars_per_token
    # Keep every system message (a workspace may build persona + a separate
    # recalled/reasoning context note as two system turns) — only history/user/
    # assistant turns are ever trimmed below. But the system portion itself
    # must never be allowed to exceed the budget unclipped.
    system = [m for m in messages if m.get("role") == "system"]
    rest = [m for m in messages if m.get("role") != "system"]

    total_system = sum(len(m.get("content", "")) for m in system)
    if system and total_system > budget:
        *head, last = system
        head_len = sum(len(m.get("content", "")) for m in head)
        if head_len < budget:
            room = budget - head_len
            system = head + [{**last, "content": last.get("content", "")[:room]}]
        else:
            # Even the earlier system messages alone meet/exceed the budget:
            # clip them in order, keeping the first (persona) message as
            # intact as possible, and drop the last entirely (no room left).
            clipped, used_head = [], 0
            for m in head:
                room = budget - used_head
                if room <= 0:
                    break
                c = m.get("content", "")
                clipped.append({**m, "content": c[:room]} if len(c) > room else m)
                used_head += min(len(c), room)
            system = clipped

    kept, used = [], sum(len(m.get("content", "")) for m in system)
    for m in reversed(rest):                       # keep newest first
        c = len(m["content"])
        if used + c > budget and kept:
            break
        # hard-clip a single oversized message so one paste can't blow the cap
        if c > budget:
            m = {**m, "content": m["content"][: budget - used]}
            c = len(m["content"])
        kept.append(m); used += c
    return system + list(reversed(kept))


def _extract_json(text: str) -> Any:
    text = text.strip()
    # Strip code fences if the model added them despite instructions.
    fence = re.search(r"```(?:json)?\s*(.*?)```", text, re.DOTALL)
    if fence:
        text = fence.group(1).strip()
    try:
        return json.loads(text)
    except Exception:
        pass
    # Fall back to the first balanced {...} or [...] span.
    for opener, closer in (("{", "}"), ("[", "]")):
        start = text.find(opener)
        end = text.rfind(closer)
        if 0 <= start < end:
            try:
                return json.loads(text[start : end + 1])
            except Exception:
                continue
    return {}
