"""Where a specialist operation can run (spec §3.4, execution router): a small model on its own
llama-server, the pinned internal model, Needle 3 in-process, GraphMemory's embedder, or nothing.

Every backend says what it can do (`can`), where it runs (`where`: cpu | gpu | remote | in-process)
and whether it answers now (`available`, cached briefly). None of them is the user's primary LLM.
"""
from __future__ import annotations

import threading
import time

from Core.config import setting

HEALTH_TTL_S = setting("HERZIAN_MODELS_HEALTH_TTL_S", 30.0, "Seconds a specialist backend's health check is trusted.")
SPECIALIST_TIMEOUT_S = setting("HERZIAN_SPECIALIST_TIMEOUT_S", 60.0, "Seconds one specialist model call may take.")



def strip_thoughts(text: str) -> str:
    """A reply without a thinking model's <think> block (closed, or cut off by the token limit)."""
    import re
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.S)
    if "<think>" in text:
        text = text.split("<think>", 1)[0]
    return text.strip()

class Backend:
    name = "?"
    can: tuple[str, ...] = ()
    where = "in-process"
    model_id = "?"

    def available(self) -> bool:
        return True

    def complete(self, messages: list[dict], max_tokens: int) -> str:
        raise NotImplementedError

    def embed(self, texts: list[str]) -> list[list[float]]:
        raise NotImplementedError

    def describe(self) -> dict:
        return {"name": self.name, "can": list(self.can), "where": self.where, "model": self.model_id}


class _Checked(Backend):
    def __init__(self):
        self._ok: tuple[float, bool] = (0.0, False)
        self._lock = threading.Lock()

    def _probe(self) -> bool:
        return True

    def available(self) -> bool:
        with self._lock:
            t, ok = self._ok
            if time.time() - t < float(HEALTH_TTL_S):
                return ok
            try:
                ok = bool(self._probe())
            except Exception:
                ok = False
            self._ok = (time.time(), ok)
            return ok


class ServerBackend(_Checked):
    """An OpenAI-compatible server (llama-server) holding a small model: chat and/or embeddings."""

    def __init__(self, name: str, url: str, can: tuple[str, ...], api_key: str = "", where: str = "gpu", model: str = ""):
        super().__init__()
        self.name, self.url, self.can, self.api_key, self.where = name, (url or "").rstrip("/"), can, api_key, where
        self.model_id = model or name

    def _headers(self) -> dict:
        return {"Authorization": f"Bearer {self.api_key}"} if self.api_key else {}

    def _probe(self) -> bool:
        if not self.url:
            return False
        import httpx
        r = httpx.get(self.url + "/health", headers=self._headers(), timeout=2.0)
        if r.status_code == 404:
            r = httpx.get(self.url + "/v1/models", headers=self._headers(), timeout=2.0)
        if r.status_code == 200:
            try:
                data = r.json().get("data") or []
                if data and data[0].get("id"):
                    self.model_id = str(data[0]["id"])
            except Exception:
                pass
        return r.status_code == 200

    def complete(self, messages: list[dict], max_tokens: int) -> str:
        import httpx
        body = {"messages": messages, "max_tokens": int(max_tokens), "temperature": 0.0, "stream": False}
        r = httpx.post(self.url + "/v1/chat/completions", json=body, headers=self._headers(), timeout=float(SPECIALIST_TIMEOUT_S))
        r.raise_for_status()
        msg = r.json()["choices"][0]["message"]
        return strip_thoughts(msg.get("content") or "")

    def embed(self, texts: list[str]) -> list[list[float]]:
        import httpx
        r = httpx.post(self.url + "/v1/embeddings", json={"input": list(texts)}, headers=self._headers(),
                       timeout=float(SPECIALIST_TIMEOUT_S))
        r.raise_for_status()
        rows = sorted(r.json()["data"], key=lambda d: d.get("index", 0))
        return [list(map(float, d["embedding"])) for d in rows]


class InternalBackend(Backend):
    """The pinned internal model (core/internal.py), usually the same llama-server as the cortex."""
    name, can, where = "internal", ("complete", "reason"), "gpu"     # the cortex itself thinks hard steps through

    def __init__(self, get_internal):
        self._get = get_internal                     # a function: the internal model may come up later

    @property
    def model_id(self) -> str:
        try:
            return self._get().model_id
        except Exception:
            return "none"

    def available(self) -> bool:
        try:
            return self._get().model_id != "none"
        except Exception:
            return False

    def complete(self, messages: list[dict], max_tokens: int) -> str:
        text, _ = self._get().complete(messages, max_tokens)
        return (text or "").strip()


class NeedleBackend(Backend):
    """Needle 3 in-process (Cactus, CPU): embeddings. Shares the router's loaded model when there is one."""
    name, can, where, model_id = "needle", ("embed",), "cpu", "needle3"

    def __init__(self, get_embedder):
        self._get = get_embedder

    def available(self) -> bool:
        return self._get() is not None

    def embed(self, texts: list[str]) -> list[list[float]]:
        e = self._get()
        return [list(e.embed(t)) for t in texts]


class GraphEmbedderBackend(Backend):
    """GraphMemory's own embedder (MiniLM or the hashing fallback): always there, fast, general text."""
    name, can, where = "graph", ("embed",), "in-process"

    def __init__(self, embedder):
        self.e = embedder
        self.model_id = type(embedder).__name__

    def available(self) -> bool:
        return self.e is not None

    def embed(self, texts: list[str]) -> list[list[float]]:
        return [list(map(float, self.e.embed(t))) for t in texts]


EXTRACTIVE_LINES = setting("HERZIAN_EXTRACTIVE_LINES", 12, "Lines the extractive (model-free) summarizer keeps.")
_KEEP = ("error", "fail", "pass", "decid", "because", "todo", "left", "changed", "created", "fixed", "goal")


class ExtractiveSummarizer(Backend):
    """An internal mechanism, no model: keeps the log's most informative lines (files, outcomes, decisions,
    words the log repeats), in their original order. Always up; the router prefers a model that earns more."""
    name, can, where, model_id = "extractive", ("summarize",), "in-process", "extractive-v1"

    def complete(self, messages: list[dict], max_tokens: int) -> str:
        import re
        text = next((m.get("content") or "" for m in reversed(messages) if m.get("role") == "user"), "")
        lines = list(dict.fromkeys(l.strip() for l in text.splitlines() if len(l.strip()) > 12))   # repeats once
        if not lines:
            return ""
        freq: dict[str, int] = {}
        for l in lines:
            for w in set(re.findall(r"[a-z_][a-z0-9_./-]{3,}", l.lower())):
                freq[w] = freq.get(w, 0) + 1

        def score(i_l):
            i, l = i_l
            low = l.lower()
            return (sum(freq.get(w, 0) for w in set(re.findall(r"[a-z_][a-z0-9_./-]{3,}", low))) / (1 + len(low) / 80)
                    + 3 * any(k in low for k in _KEEP) + 2 * bool(re.search(r"\w+\.\w{1,4}\b", l)) + i / (10 * len(lines)))
        keep = sorted(sorted(enumerate(lines), key=score, reverse=True)[:int(EXTRACTIVE_LINES)])
        budget = max_tokens * 4
        out, n = [], 0
        for _, l in keep:
            if n + len(l) > budget:
                break
            out.append("- " + l[:300])
            n += len(l)
        return "\n".join(out)
