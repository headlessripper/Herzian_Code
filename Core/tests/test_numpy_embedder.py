"""The packaged app embeds memories without torch: a numpy forward pass over the same MiniLM weights must give the
same vectors the torch path gives, so a bundled Alpha recalls exactly what the developer's Alpha recalls."""
import importlib.util

import numpy as np
import pytest

from Memory_Drive.GraphMemory import embeddings as E

MODEL = E.find_local_st_model()
needs_model = pytest.mark.skipif(MODEL is None, reason="no local MiniLM model folder")
TEXTS = ["Fix quoted newlines in read_csv", "The staging database is read-only on Fridays",
         "a", "Always use LF line endings in csvio and never write CRLF to output files " * 6]


@needs_model
@pytest.mark.skipif(importlib.util.find_spec("torch") is None, reason="torch not installed")
def test_numpy_bert_matches_the_torch_embedder():
    ref = E.LocalTransformerEmbedder(MODEL, device="cpu").embed_many(TEXTS)
    got = E.NumpyBertEmbedder(MODEL).embed_many(TEXTS)
    assert got.shape == ref.shape and got.dtype == np.float32
    cos = (got * ref).sum(axis=1)
    assert cos.min() > 0.9999, cos


@needs_model
def test_numpy_bert_is_normalised_and_ranks_by_meaning():
    e = E.NumpyBertEmbedder(MODEL)
    q, near, far = e.embed("csv parser newline bug"), e.embed("read_csv breaks on quoted newlines"), e.embed("a recipe for bread")
    assert abs(float(np.linalg.norm(q)) - 1.0) < 1e-4
    assert float(q @ near) > float(q @ far)


@needs_model
def test_the_default_embedder_runs_without_torch(monkeypatch):
    monkeypatch.setattr(E, "EMBED_BACKEND", "numpy")
    assert isinstance(E.get_default_embedder(), E.NumpyBertEmbedder)
