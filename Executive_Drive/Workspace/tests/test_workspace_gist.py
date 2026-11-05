from Memory_Drive.GraphMemory.graph_memory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
from Executive_Drive.Workspace.workspace import GlobalWorkspace


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder(dim=64))


class GistLLM:
    def ask(self, prompt, system=None, **kw):
        return "The person said they love cars."


class BoomLLM:
    def ask(self, prompt, system=None, **kw):
        raise RuntimeError("llm down")


def test_reflect_encodes_the_gist(tmp_path):
    mem = _mem(tmp_path)
    ws = GlobalWorkspace(llm=GistLLM(), memory=mem)
    ws._reflect("i love cars", "nice", recalled=[], cues=["cars"])
    contents = [o.content for o in mem.storage.observations_with_meta()]
    assert any(c.startswith("The person said they love cars.") for c in contents)
    assert any('in their words: "' in c for c in contents)      # the details stay exact
    assert not any("[user]" in c or "[alpha]" in c for c in contents)


def test_reflect_falls_back_to_stripped_summary_when_gist_fails(tmp_path):
    mem = _mem(tmp_path)
    ws = GlobalWorkspace(llm=BoomLLM(), memory=mem)
    ws._reflect("i love cars", "nice", recalled=[], cues=["cars"])
    contents = [o.content for o in mem.storage.observations_with_meta()]
    assert contents, "the turn must still be encoded when gist generation fails"
    assert not any("[user]" in c or "[alpha]" in c for c in contents)   # no dialogue markers
