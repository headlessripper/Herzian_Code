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
    ) -> str:
        """Chat completion. `messages` is [{'role','content'}, ...].
        Returns the assistant text (the same field Alpha read from OpenRouter:
        choices[0].message.content)."""
        out = self._llm.create_chat_completion(
            messages=messages,
            max_tokens=max_tokens,
            temperature=temperature,
            stop=stop or [],
        )
        return out["choices"][0]["message"]["content"].strip()

    def chat_stream(
        self,
        messages: list[dict[str, str]],
        max_tokens: int = 256,
        temperature: float = 0.2,
        stop: list[str] | None = None,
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
