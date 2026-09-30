"""Tests for the local semantic embedder. Skipped automatically if no local
sentence-transformers model folder is present, so the suite still runs anywhere."""

import numpy as np
import pytest

from Memory_Drive.GraphMemory.embeddings import (
    LocalTransformerEmbedder,
    cosine,
    find_local_st_model,
)

MODEL_PATH = find_local_st_model()
pytestmark = pytest.mark.skipif(
    MODEL_PATH is None, reason="no local sentence-transformers model folder found"
)


@pytest.fixture(scope="module")
def embedder():
    return LocalTransformerEmbedder(MODEL_PATH)


def test_output_is_normalized(embedder):
    v = embedder.embed("the brain stores memories as a graph")
    assert abs(np.linalg.norm(v) - 1.0) < 1e-4
    assert v.shape == (embedder.dim,)


def test_semantic_similarity_beats_unrelated(embedder):
    anchor = embedder.embed("Einstein studied physics and relativity")
    related = embedder.embed("physics is the study of the universe")
    unrelated = embedder.embed("I bought groceries at the store")
    assert cosine(anchor, related) > cosine(anchor, unrelated)


def test_deterministic(embedder):
    a = embedder.embed("associative memory")
    b = embedder.embed("associative memory")
    assert np.allclose(a, b, atol=1e-5)
