import numpy as np

from Memory_Drive.GraphMemory.embeddings import HashingEmbedder, cosine


def test_hashing_embedder_deterministic():
    e = HashingEmbedder(dim=128)
    v1 = e.embed("the brain stores memories")
    v2 = e.embed("the brain stores memories")
    assert np.allclose(v1, v2)


def test_hashing_embedder_is_normalized():
    e = HashingEmbedder(dim=128)
    v = e.embed("hello world")
    assert abs(np.linalg.norm(v) - 1.0) < 1e-5


def test_overlapping_text_is_more_similar():
    e = HashingEmbedder(dim=512)
    base = e.embed("neurons fire and wire together")
    close = e.embed("neurons fire together in the brain")
    far = e.embed("stock market prices rose today")
    assert cosine(base, close) > cosine(base, far)


def test_empty_text_returns_zero_vector():
    e = HashingEmbedder(dim=64)
    v = e.embed("")
    assert np.linalg.norm(v) == 0.0
