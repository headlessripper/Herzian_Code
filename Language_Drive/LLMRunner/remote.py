"""The cortex over the network: llama.cpp's llama-server (OpenAI-compatible API)
running on another machine, e.g. the laptop with the bigger GPU.

`RemoteLLM` keeps `LocalLLM`'s interface (chat, chat_stream, ask, ask_stream,
json, set_seed, model_id), so the mind never knows where its cortex runs.
Every call is still serialized through the shared generation lock."""
from __future__ import annotations

import json
import logging
from typing import Callable

from Core.config import setting

from .llm import (MAX_TOKENS, REPEAT_PENALTY, TEMPERATURE, TOP_K, TOP_P, _GENERATION_LOCK,
                  LocalLLM, _strip_think)

BACKEND = setting("ALPHA_LLM_BACKEND", "local",
                  "Where the cortex runs: local (llama-cpp-python here) or remote (a llama-server).")
URL = setting("ALPHA_LLM_URL", "http://127.0.0.1:8080", "Base URL of the llama-server cortex (backend remote).")
API_KEY = setting("ALPHA_LLM_API_KEY", "", "API key for the llama-server cortex; keep it in .env.local.")
TIMEOUT_S = setting("ALPHA_LLM_TIMEOUT_S", 300.0, "Seconds to wait for the remote cortex.")
THINKING = setting("ALPHA_LLM_THINKING", False,
                   "Let a hybrid thinking model (e.g. Qwen3.5) reason before answering.")

log = logging.getLogger("alpha.llm")


class RemoteCortexError(RuntimeError):
    """The remote cortex could not be reached or refused the request."""


def _one_system_first(messages):
    """Fold every system message into a single leading one. Newer chat templates
    (Qwen3.5) raise 'System message must be at the beginning' on a second system
    message, and Alpha sends its persona and its recalled context as two."""
    system = [m.get("content") or "" for m in messages if m.get("role") == "system"]
    rest = [m for m in messages if m.get("role") != "system"]
    return ([{"role": "system", "content": "\n\n".join(s for s in system if s)}] if system else []) + rest


class RemoteLLM(LocalLLM):
    def __init__(self, url: str = URL, api_key: str = API_KEY, timeout: float = TIMEOUT_S,
                 transport=None, thinking: bool = THINKING):
        import httpx
        self.url = url.rstrip("/")
        self.model_path = self.url
        self.thinking = bool(thinking)
        self._reasoning = False            # the server splits out thinking; no think floor
        self._seed = None
        self._model = None
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = httpx.Client(base_url=self.url, headers=headers, timeout=timeout,
                                  transport=transport)

    @property
    def model_id(self) -> str:
        if self._model is None:
            try:
                data = self._http.get("/v1/models").json()
                self._model = str((data.get("data") or [{}])[0].get("id") or "") or None
            except Exception:
                pass
        return self._model or f"remote:{self.url}"

    def health(self) -> bool:
        try:
            return self._http.get("/health").status_code == 200
        except Exception:
            return False

    def set_seed(self, seed: int) -> bool:
        self._seed = int(seed)
        return True

    def _payload(self, messages, max_tokens, temperature, stop, repeat_penalty, top_p, top_k,
                 stream, think) -> dict:
        p = {"messages": _one_system_first(messages), "max_tokens": max_tokens, "temperature": temperature,
             "stop": stop or [], "repeat_penalty": repeat_penalty, "top_p": top_p, "top_k": top_k,
             "stream": stream,
             "chat_template_kwargs": {"enable_thinking": self.thinking if think is None else bool(think)}}
        if self._seed is not None:
            p["seed"] = self._seed
        return p

    def _refused(self, status: int, text: str) -> RemoteCortexError:
        return RemoteCortexError(f"cortex at {self.url} answered {status}: {text[:200]}")

    def chat(self, messages, max_tokens: int = MAX_TOKENS, temperature: float = TEMPERATURE,
             stop=None, repeat_penalty: float = REPEAT_PENALTY, top_p: float = TOP_P,
             top_k: int = TOP_K, think=None) -> str:
        import httpx
        payload = self._payload(messages, max_tokens, temperature, stop, repeat_penalty,
                                top_p, top_k, False, think)
        last = None
        with _GENERATION_LOCK:
            for _ in range(2):                         # one retry on a dropped connection
                try:
                    r = self._http.post("/v1/chat/completions", json=payload)
                    break
                except httpx.TransportError as e:
                    last = e
            else:
                raise RemoteCortexError(f"cortex unreachable at {self.url}: {last}") from last
        if r.status_code >= 400:
            raise self._refused(r.status_code, r.text)
        msg = (r.json().get("choices") or [{}])[0].get("message") or {}
        return _strip_think(msg.get("content") or "")

    def chat_stream(self, messages, max_tokens: int = MAX_TOKENS, temperature: float = TEMPERATURE,
                    stop=None, repeat_penalty: float = REPEAT_PENALTY, top_p: float = TOP_P,
                    top_k: int = TOP_K, on_token: Callable[[str], None] | None = None,
                    on_think: Callable[[str], None] | None = None, think=None) -> str:
        import httpx
        payload = self._payload(messages, max_tokens, temperature, stop, repeat_penalty,
                                top_p, top_k, True, think)
        parts: list[str] = []
        with _GENERATION_LOCK:
            for attempt in range(2):
                try:
                    with self._http.stream("POST", "/v1/chat/completions", json=payload) as r:
                        if r.status_code >= 400:
                            raise self._refused(r.status_code, r.read().decode("utf-8", "replace"))
                        for line in r.iter_lines():
                            if not line.startswith("data:"):
                                continue
                            data = line[5:].strip()
                            if data == "[DONE]":
                                break
                            try:
                                chunk = json.loads(data)
                            except ValueError:
                                continue
                            delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
                            if delta.get("reasoning_content") and on_think is not None:
                                on_think(delta["reasoning_content"])
                            content = delta.get("content")
                            if content:
                                parts.append(content)
                                if on_token is not None:
                                    on_token(content)
                    break
                except httpx.TransportError as e:
                    if parts or attempt:               # never replay a half-streamed reply
                        raise RemoteCortexError(f"cortex unreachable at {self.url}: {e}") from e
        return _strip_think("".join(parts))


def make_llm():
    """The cortex this machine is configured for (ALPHA_LLM_BACKEND)."""
    if str(BACKEND).strip().lower() == "remote":
        return RemoteLLM()
    return LocalLLM()
