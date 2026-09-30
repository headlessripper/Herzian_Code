"""
LocalLLM loads Alpha.gguf (Meta Llama 3.2 1B Instruct, Q8_0) and runs it
locally via llama-cpp-python. This replaces every cloud LLM call Alpha made to
OpenRouter: no API key, no network, fully local and private.

llama_cpp is imported lazily so the rest of the codebase (and the test suite) can
be developed without the model loaded.
"""

from __future__ import annotations

import json
import os
import re
import threading
from typing import Any, Callable

from Core.config import setting

from .config import DEFAULTS, find_model

# Sampling defaults for every generation that doesn't set its own.
MAX_TOKENS = setting("ALPHA_LLM_MAX_TOKENS", 256, "Default max new tokens per generation.")
TEMPERATURE = setting("ALPHA_LLM_TEMPERATURE", 0.2, "Default sampling temperature.")
REPEAT_PENALTY = setting("ALPHA_LLM_REPEAT_PENALTY", 1.15,
                         "Repetition penalty (curbs verbatim loops in small local models).")
TOP_P = setting("ALPHA_LLM_TOP_P", 0.9, "Nucleus sampling cutoff.")
TOP_K = setting("ALPHA_LLM_TOP_K", 40, "Top-k sampling cutoff.")
CHARS_PER_TOKEN = setting("ALPHA_LLM_CHARS_PER_TOKEN", 4,
                          "Rough characters per token when trimming prompts to a token budget.")

# Names that mark a chain-of-thought "reasoning" model whose output opens with a
# <think>...</think> block (DeepSeek-R1 distills, QwQ, etc.).
_REASONING_RE = re.compile(r"r1|deepseek|distill|qwq|reason", re.IGNORECASE)

# A complete <think>...</think> block.
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)


def _strip_think(text: str) -> str:
    """Remove a reasoning model's chain-of-thought so only its answer remains.

    Handles three shapes: a complete ``<think>...</think>`` block; the
    DeepSeek-R1 case where the chat template opens ``<think>`` implicitly so the
    model emits only the CLOSING ``</think>`` before the answer (keep the tail);
    and a dangling unterminated ``<think>`` with nothing usable after it. Safe on
    plain output that carries no think markers at all it is returned unchanged,
    so non-reasoning models and FakeLLMs in tests are unaffected."""
    if not text:
        return text
    if "<think>" not in text and "</think>" not in text:
        return text.strip()          # plain output: preserve the .strip() contract
    text = _THINK_BLOCK_RE.sub("", text)
    if "</think>" in text:                 # implicit-open case: keep the answer tail
        text = text.rsplit("</think>", 1)[-1]
    if "<think>" in text:                  # unterminated open: nothing usable follows
        text = text.split("<think>", 1)[0]
    return text.strip()


# One generation at a time. A llama.cpp context is not thread-safe, and its CUDA
# memory pool asserts (GGML_ASSERT(ptr == pool_addr + pool_used)) when two
# threads generate at once, e.g. the sleep thread naming categories while a turn
# streams. Reentrant, so a callback that generates again on the same thread is fine.
_GENERATION_LOCK = threading.RLock()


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
        # Reasoning models emit a <think> block: detect from the filename so the
        # runner can budget a think_floor and strip the thought from output.
        self._reasoning = bool(_REASONING_RE.search(os.path.basename(path)))
        self._think_floor = int(cfg.get("think_floor", 640))
        self._llm = Llama(
            model_path=path,
            n_ctx=cfg["n_ctx"],
            n_threads=cfg["n_threads"],
            n_gpu_layers=cfg["n_gpu_layers"],
            chat_format=cfg["chat_format"],
            verbose=cfg["verbose"],
        )

    def _floor(self, max_tokens: int) -> int:
        """Lift a call site's token budget to the think_floor on a reasoning
        model so it can finish thinking AND still answer; a no-op otherwise.
        getattr defaults keep instances built via __new__ (tests) working."""
        if getattr(self, "_reasoning", False):
            return max(max_tokens, getattr(self, "_think_floor", 640))
        return max_tokens

    def set_seed(self, seed: int) -> bool:
        """Reseed sampling so a scripted run replays the same way (the Proving
        Ground seeds per scenario/trial). Live Alpha never calls this. Fail-soft:
        False when the backend cannot be reseeded."""
        try:
            self._llm.set_seed(int(seed))
            return True
        except Exception:
            return False

    @property
    def model_id(self) -> str:
        """The GGUF filename, so a cortex swap is never mistaken for organ progress."""
        return os.path.basename(getattr(self, "model_path", "") or "unknown")

    # ---- core generation --------------------------------------------------
    def chat(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = MAX_TOKENS,
        temperature: float = TEMPERATURE,
        stop: list[str] | None = None,
        repeat_penalty: float = REPEAT_PENALTY,
        top_p: float = TOP_P,
        top_k: int = TOP_K,
    ) -> str:
        """Chat completion. `messages` is [{'role','content'}, ...].
        Returns the assistant text (the same field Alpha read from OpenRouter:
        choices[0].message.content). The sampling defaults (repeat_penalty/top_p/top_k)
        curb the verbatim repetition observed from the small local chat model.
        On a reasoning model the budget is floored so the <think> block can
        complete, and that block is stripped from the returned answer."""
        with _GENERATION_LOCK:
            out = self._llm.create_chat_completion(
                messages=messages,
                max_tokens=self._floor(max_tokens),
                temperature=temperature,
                stop=stop or [],
                repeat_penalty=repeat_penalty,
                top_p=top_p,
                top_k=top_k,
            )
        return _strip_think(out["choices"][0]["message"]["content"])

    def chat_stream(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = MAX_TOKENS,
        temperature: float = TEMPERATURE,
        stop: list[str] | None = None,
        repeat_penalty: float = REPEAT_PENALTY,
        top_p: float = TOP_P,
        top_k: int = TOP_K,
        on_token: Callable[[str], None] | None = None,
        on_think: Callable[[str], None] | None = None,
    ) -> str:
        """Streaming chat completion. Calls on_token(delta) for each answer chunk
        as it is produced, and returns the full assembled reply (the same string
        chat() would have returned). On a reasoning model the budget is floored so
        the <think> block completes; its chain-of-thought is routed to on_think
        (for a live inner-monologue view) instead of on_token, and stripped from
        the return so the reply and stored history stay clean."""
        with _GENERATION_LOCK:     # held until the stream is fully drained
            return self._chat_stream(messages, max_tokens, temperature, stop, repeat_penalty,
                                     top_p, top_k, on_token, on_think)

    def _chat_stream(self, messages, max_tokens, temperature, stop, repeat_penalty,
                     top_p, top_k, on_token, on_think) -> str:
        parts: list[str] = []
        # On a reasoning model the stream opens inside the (implicit) think block.
        # Route think text to on_think until </think>, then answer to on_token.
        # buf holds unemitted think text so a </think> split across chunks is
        # still caught (we hold back up to len(tag)-1 trailing chars).
        in_think = getattr(self, "_reasoning", False)
        tag = "</think>"
        buf = ""
        for chunk in self._llm.create_chat_completion(
            messages=messages,
            max_tokens=self._floor(max_tokens),
            temperature=temperature,
            stop=stop or [],
            repeat_penalty=repeat_penalty,
            top_p=top_p,
            top_k=top_k,
            stream=True,
        ):
            delta = (chunk.get("choices") or [{}])[0].get("delta", {}).get("content")
            if not delta:
                continue
            parts.append(delta)
            if not in_think:
                if on_token is not None:
                    on_token(delta)
                continue
            buf += delta
            idx = buf.find(tag)
            if idx != -1:                              # reached end of thinking
                if on_think is not None and buf[:idx]:
                    on_think(buf[:idx])
                answer_tail = buf[idx + len(tag):]
                buf = ""
                in_think = False
                if answer_tail and on_token is not None:
                    on_token(answer_tail)
            else:                                      # still thinking: emit all
                safe = buf[:-(len(tag) - 1)] if len(buf) >= len(tag) else ""
                if safe:
                    if on_think is not None:
                        on_think(safe)
                    buf = buf[len(safe):]
        if in_think and buf and on_think is not None:  # unterminated think tail
            on_think(buf)
        return _strip_think("".join(parts))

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


def budget_messages(messages, max_tokens, chars_per_token=CHARS_PER_TOKEN):
    """Trim a chat-role message list to roughly fit a token budget (approx.
    chars_per_token chars/token). Keeps all system messages and the newest
    history turns, dropping oldest middle history first; a single oversized
    non-system message is hard-clipped rather than dropped outright. System
    content is hard-capped too if the summed system length alone exceeds the
    budget, the LAST system message (the growable recalled/reasoning context
    note) is clipped so total system length can never exceed the budget on its
    own, preserving the first (persona) system message whole wherever there's
    room for it. Without this, an oversized system prompt sails through
    unclipped the exact unguarded path that triggers a decode failure
    (D11: llama_decode returned -1). Pure function importable without
    loading llama-cpp."""
    if not messages:
        return messages
    budget = max_tokens * chars_per_token
    # Keep every system message (a workspace may build persona + a separate
    # recalled/reasoning context note as two system turns) only history/user/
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
