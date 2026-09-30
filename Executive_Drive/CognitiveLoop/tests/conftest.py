"""Shared fixtures. Uses GraphMemory with the fast deterministic hashing
embedder so the loop tests never depend on a downloaded model."""

import pytest

from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder


@pytest.fixture
def memory(tmp_path):
    m = GraphMemory(str(tmp_path / "loop.sqlite"), embedder=HashingEmbedder(dim=512))
    yield m
    m.close()
