from Memory_Drive.GraphMemory.graph_memory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
from Memory_Drive.Episodic.episodic import EpisodicMemory


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder(dim=64))


def test_encode_stores_the_gist_as_content(tmp_path):
    mem = _mem(tmp_path)
    epi = EpisodicMemory(mem)
    epi.encode("i love cars", "nice", feeling="content",
               gist="The person said they love cars; Alpha felt content.")
    contents = [o.content for o in mem.storage.observations_with_meta()]
    assert 'The person said they love cars; Alpha felt content. (in their words: "i love cars")' in contents
    assert not any("[user]" in c or "[alpha]" in c for c in contents)   # no transcript stored


def test_encode_without_gist_keeps_legacy_transcript(tmp_path):
    mem = _mem(tmp_path)
    epi = EpisodicMemory(mem)
    epi.encode("hello there", "hi", feeling="calm")
    contents = [o.content for o in mem.storage.observations_with_meta()]
    assert any(c.startswith("[user] hello there") for c in contents)    # fallback path intact
