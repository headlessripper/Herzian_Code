"""The partner: a small chat model writing what a simulated person says next.

It runs on the machine doing the practice: llama-cpp-python with a GGUF from
models/ (the user's Alpha.gguf), or any llama-server (ALPHA_PARTNER_URL). Its
output is only ever what the person said: cleaned to a short message, never
treated as an instruction to anything."""
from __future__ import annotations

import json
import logging
import os
import re
import urllib.request

from Core.config import setting
from Core.paths import ROOT

log = logging.getLogger(__name__)

MODEL = setting("ALPHA_PARTNER_MODEL", "Alpha.gguf", "The practice partner's GGUF (in models/, or a full path).")
URL = setting("ALPHA_PARTNER_URL", "", "A llama-server for the practice partner instead of loading the GGUF here.")
GPU_LAYERS = setting("ALPHA_PARTNER_GPU_LAYERS", 0, "Partner model layers on the GPU (-1 all, 0 CPU only).")
CONTEXT = setting("ALPHA_PARTNER_CONTEXT", 2048, "Context window of the practice partner (tokens).")
MAX_TOKENS = setting("ALPHA_PARTNER_MAX_TOKENS", 80, "Longest message the practice partner writes (tokens).")
TEMPERATURE = setting("ALPHA_PARTNER_TEMPERATURE", 0.9, "Sampling temperature of the practice partner.")
API_KEY = setting("ALPHA_PARTNER_API_KEY", "",
                  "API key for a partner llama-server (empty: the cortex's ALPHA_LLM_API_KEY is tried).")
HISTORY = setting("ALPHA_PARTNER_HISTORY", 8, "Messages of the conversation the partner sees.")
MAX_CHARS = 280

_LABEL = re.compile(r"^\s*(?:\*\*)?[A-Za-z][\w .'-]{0,24}(?:\*\*)?\s*:\s*")


def _cortex_key() -> str:
    try:
        from Language_Drive.LLMRunner.remote import API_KEY as CORTEX_KEY
        return CORTEX_KEY or ""
    except Exception:
        return ""


def clean(text: str, name: str = "") -> str:
    """A person's message: the first line or two, no role labels or quotes."""
    t = (text or "").replace("\r", "")
    t = re.sub(r"<think>.*?</think>", "", t, flags=re.DOTALL)
    lines = [ln.strip() for ln in t.split("\n") if ln.strip()]
    out = []
    for ln in lines:
        low = ln.lower()
        if low.startswith(("alpha:", "assistant:", "ai:")):
            break                                   # it started writing Alpha's side: stop there
        ln = _LABEL.sub("", ln) if (name and ln.lower().startswith(name.lower())) or ln.lower().startswith(("user:", "me:")) else ln
        out.append(ln.strip(' "“”'))
        if len(out) >= 2:
            break
    msg = " ".join(out).strip()
    return msg[:MAX_CHARS].rstrip() if msg else ""


class Partner:
    """chat(system, messages) -> the person's next message. `backend` may be a
    callable (system, messages) -> str, for tests or another model."""

    def __init__(self, model: str | None = None, url: str | None = None, backend=None):
        self.model = model or MODEL
        self.url = URL if url is None else url
        self._backend = backend
        self._llm = None

    def _path(self) -> str:
        return self.model if os.path.isabs(self.model) else os.path.join(ROOT, "models", self.model)

    def _local(self, system: str, messages: list[dict]) -> str:
        if self._llm is None:
            from llama_cpp import Llama
            path = self._path()
            if not os.path.exists(path):
                raise FileNotFoundError(f"partner model not found: {path} (set ALPHA_PARTNER_MODEL)")
            self._llm = Llama(model_path=path, n_ctx=int(CONTEXT), n_gpu_layers=int(GPU_LAYERS), verbose=False)
        r = self._llm.create_chat_completion(messages=[{"role": "system", "content": system}] + messages,
                                             max_tokens=int(MAX_TOKENS), temperature=float(TEMPERATURE))
        return r["choices"][0]["message"]["content"] or ""

    def _remote(self, system: str, messages: list[dict]) -> str:
        body = json.dumps({"messages": [{"role": "system", "content": system}] + messages,
                           "max_tokens": int(MAX_TOKENS), "temperature": float(TEMPERATURE),
                           # a reasoning model would spend the whole budget thinking: just talk
                           "chat_template_kwargs": {"enable_thinking": False}}).encode()
        headers = {"Content-Type": "application/json"}
        key = API_KEY or os.environ.get("ALPHA_LLM_API_KEY", "") or _cortex_key()
        if key:
            headers["Authorization"] = f"Bearer {key}"
        req = urllib.request.Request(self.url.rstrip("/") + "/v1/chat/completions", data=body, headers=headers)
        with urllib.request.urlopen(req, timeout=120) as r:
            return json.loads(r.read())["choices"][0]["message"]["content"] or ""

    def say(self, system: str, conversation: list[tuple[str, str]], name: str = "") -> str:
        """conversation: (speaker, text) with speaker "me" (the person) or "alpha".
        The partner plays the person: their lines are its own (assistant)."""
        msgs = [{"role": "assistant" if who == "me" else "user", "content": text}
                for who, text in conversation[-int(HISTORY):]]
        if not msgs or msgs[-1]["role"] == "assistant":
            msgs.append({"role": "user", "content": "(it is your turn to write)"})
        try:
            if self._backend is not None:
                raw = self._backend(system, msgs)
            elif self.url:
                raw = self._remote(system, msgs)
            else:
                raw = self._local(system, msgs)
        except FileNotFoundError:
            raise
        except Exception as e:
            log.error("partner failed: %s", e)
            return ""
        return clean(raw, name)
