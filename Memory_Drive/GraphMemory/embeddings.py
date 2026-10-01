"""
Embedding backends for GraphMemory.

Brain analogy: this is the sensory-encoding step. Raw text is turned into a
fixed-length vector (a "cortical pattern") so that similar meanings land near
each other in space and can be matched by a cue later.

The Embedder is pluggable on purpose:

  * SentenceTransformerEmbedder  -> real semantic embeddings (all-MiniLM-L6-v2).
    Used automatically when `sentence-transformers` is installed. Offline, free,
    private.

  * HashingEmbedder -> zero-dependency fallback. Deterministic bag-of-tokens
    hashed into a fixed dimension. Not truly semantic, but overlapping words map
    to nearby vectors, which is enough to develop and test the whole memory
    system without downloading a model.

`get_default_embedder()` picks the best available backend.
"""

from __future__ import annotations

import math
import os
import re
from typing import Protocol, runtime_checkable

import numpy as np

from Core.config import setting

ST_MODEL = setting("ALPHA_EMBED_MODEL", "all-MiniLM-L6-v2",
                   "sentence-transformers model used when no local model folder is found.")
MAX_LENGTH = setting("ALPHA_EMBED_MAX_TOKENS", 128, "Tokens of text embedded (longer text is cut).")
HASH_DIM = setting("ALPHA_EMBED_HASH_DIM", 256, "Width of the dependency-free fallback embedder.")

_TOKEN_RE = re.compile(r"[a-z0-9]+")


def _tokenize(text: str) -> list[str]:
    return _TOKEN_RE.findall(text.lower())


@runtime_checkable
class Embedder(Protocol):
    """Anything that turns text into a unit-length vector of fixed size."""

    dim: int

    def embed(self, text: str) -> np.ndarray:
        ...


def _l2_normalize(vec: np.ndarray) -> np.ndarray:
    norm = float(np.linalg.norm(vec))
    if norm == 0.0:
        return vec
    return vec / norm


class HashingEmbedder:
    """Dependency-free deterministic embedder (the fallback).

    Uses the hashing trick: each token is hashed into one of `dim` buckets and
    its count accumulated, then the vector is L2-normalized. Text sharing tokens
    produces overlapping (similar) vectors, so cosine similarity is meaningful
    enough for development and testing. Deterministic across runs and machines.
    """

    def __init__(self, dim: int = HASH_DIM):
        self.dim = dim

    def embed(self, text: str) -> np.ndarray:
        vec = np.zeros(self.dim, dtype=np.float32)
        tokens = _tokenize(text)
        if not tokens:
            return vec
        for tok in tokens:
            # Stable hash independent of PYTHONHASHSEED.
            h = 0
            for ch in tok:
                h = (h * 131 + ord(ch)) & 0xFFFFFFFF
            bucket = h % self.dim
            # Down-weight very common short tokens a little (crude IDF-ish tilt).
            weight = 1.0 + math.log(1 + len(tok))
            vec[bucket] += weight
        return _l2_normalize(vec)


class SentenceTransformerEmbedder:
    """Real semantic embeddings via sentence-transformers. Lazy-loaded."""

    def __init__(self, model_name: str = ST_MODEL):
        from sentence_transformers import SentenceTransformer  # noqa: F401

        self._model = SentenceTransformer(model_name)
        self.dim = int(self._model.get_sentence_embedding_dimension())
        self.model_name = model_name

    def embed(self, text: str) -> np.ndarray:
        vec = self._model.encode(text, normalize_embeddings=True)
        return np.asarray(vec, dtype=np.float32)

    def embed_many(self, texts: list[str], batch: int = 64) -> np.ndarray:
        vecs = self._model.encode(list(texts), batch_size=batch, normalize_embeddings=True)
        return np.asarray(vecs, dtype=np.float32)


class LocalTransformerEmbedder:
    """Load a sentence-transformers model folder using only `transformers` +
    `torch` no sentence-transformers install required.

    Reproduces the ST pipeline for MiniLM-style models: transformer -> mean
    pooling over the attention mask -> L2 normalize. Output matches what
    sentence-transformers would produce for the same model.
    """

    def __init__(self, model_path: str, max_length: int = MAX_LENGTH, device: str | None = None):
        import torch
        from transformers import AutoModel, AutoTokenizer

        self._torch = torch
        self.tokenizer = AutoTokenizer.from_pretrained(model_path)
        self.model = AutoModel.from_pretrained(model_path)
        self.model.eval()
        self.device = device or ("cuda" if torch.cuda.is_available() else "cpu")
        self.model.to(self.device)
        self.max_length = max_length
        self.dim = int(self.model.config.hidden_size)
        self.model_name = os.path.basename(os.path.normpath(model_path))

    def _mean_pool(self, last_hidden_state, attention_mask):
        mask = attention_mask.unsqueeze(-1).float()
        summed = (last_hidden_state * mask).sum(dim=1)
        counts = mask.sum(dim=1).clamp(min=1e-9)
        return summed / counts

    def embed(self, text: str) -> np.ndarray:
        return self.embed_many([text])[0]

    def embed_many(self, texts: list[str], batch: int = 64) -> np.ndarray:
        """Embed many texts in padded batches (same vectors as `embed`)."""
        out = [self._embed_batch(list(texts[i:i + batch])) for i in range(0, len(texts), batch)]
        return np.concatenate(out) if out else np.zeros((0, self.dim), dtype=np.float32)

    def _embed_batch(self, texts: list[str]) -> np.ndarray:
        torch = self._torch
        enc = self.tokenizer(
            texts,
            padding=True,
            truncation=True,
            max_length=self.max_length,
            return_tensors="pt",
        ).to(self.device)
        with torch.no_grad():
            out = self.model(**enc)
        pooled = self._mean_pool(out.last_hidden_state, enc["attention_mask"])
        pooled = torch.nn.functional.normalize(pooled, p=2, dim=1)
        return pooled.detach().cpu().numpy().astype(np.float32)


def find_local_st_model(search_dirs: list[str] | None = None) -> str | None:
    """Find a local sentence-transformers model folder (one containing
    modules.json). Searches the given dirs, the project's models/ folder, and
    the current working directory."""
    bases = list(search_dirs or [])
    # the project's models/ folder (Memory_Drive/GraphMemory -> project root)
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    bases.append(os.path.join(root, "models"))
    bases.append(os.getcwd())
    seen: set[str] = set()
    for base in bases:
        if not base or base in seen or not os.path.isdir(base):
            continue
        seen.add(base)
        # a model folder placed directly in the base
        try:
            for name in os.listdir(base):
                candidate = os.path.join(base, name)
                if os.path.isfile(os.path.join(candidate, "modules.json")):
                    return candidate
        except OSError:
            continue
    return None


def get_default_embedder(
    prefer_semantic: bool = True, model_path: str | None = None
) -> Embedder:
    """Return the best embedder available, in order of preference:

    1. An explicit local model folder (`model_path`), via transformers.
    2. An auto-detected local sentence-transformers model folder in the cwd.
    3. sentence-transformers, if installed (downloads a model if needed).
    4. The dependency-free hashing fallback, so the system always works.
    """
    if prefer_semantic:
        path = model_path or find_local_st_model()
        if path:
            try:
                return LocalTransformerEmbedder(path)
            except Exception:
                pass
        try:
            return SentenceTransformerEmbedder()
        except Exception:
            pass
    return HashingEmbedder()


def cosine(a: np.ndarray, b: np.ndarray) -> float:
    """Cosine similarity for vectors that may or may not be normalized."""
    na = float(np.linalg.norm(a))
    nb = float(np.linalg.norm(b))
    if na == 0.0 or nb == 0.0:
        return 0.0
    return float(np.dot(a, b) / (na * nb))
