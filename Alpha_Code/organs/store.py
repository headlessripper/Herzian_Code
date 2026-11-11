"""Small durable stores the organs share: one JSON file each, written atomically
with LF endings, and an embedder for similarity."""
from __future__ import annotations

import json
import os
import tempfile
import threading

from Memory_Drive.GraphMemory.embeddings import cosine


def load_json(path: str, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def save_json(path: str, data) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=os.path.dirname(path) or ".", suffix=".tmp")
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
    os.replace(tmp, path)


class CachedEmbedder:
    """Embeds each distinct text once."""

    def __init__(self, inner):
        self.inner = inner
        self._cache: dict[str, object] = {}

    @property
    def dim(self) -> int:
        return getattr(self.inner, "dim", 0)

    def warm(self) -> None:
        getattr(self.inner, "warm", lambda: None)()

    def embed(self, text: str):
        v = self._cache.get(text)
        if v is None:
            v = self._cache[text] = self.inner.embed(text)
        return v


class LazyEmbedder:
    """The embedding model, loaded on first use (or by warm(), off the boot path): loading
    torch and the model is most of the sidecar's start-up time."""

    def __init__(self, load):
        self._load = load
        self._model = None
        self._lock = threading.Lock()

    def warm(self):
        if self._model is None:
            with self._lock:
                if self._model is None:
                    self._model = self._load()
        return self._model

    @property
    def dim(self) -> int:
        return getattr(self.warm(), "dim", 0)

    def embed(self, text: str):
        return self.warm().embed(text)


def default_embedder():
    from Memory_Drive.GraphMemory import embeddings
    return CachedEmbedder(LazyEmbedder(lambda: embeddings.get_default_embedder()))


def similarity(embedder, a: str, b: str) -> float:
    return float(cosine(embedder.embed(a), embedder.embed(b)))


def ranked(embedder, query: str, items: list, text_of, min_sim: float = 0.0, k: int = 5) -> list:
    if not items:
        return []
    q = embedder.embed(query)
    scored = [(float(cosine(q, embedder.embed(text_of(it)))), i) for i, it in enumerate(items)]
    scored = [(s, i) for s, i in scored if s >= min_sim]
    scored.sort(key=lambda x: (-x[0], x[1]))
    return [(items[i], s) for s, i in scored[:k]]
