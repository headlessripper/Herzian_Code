from Memory_Drive.GraphMemory.graph_memory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
from Executive_Drive.Workspace.workspace import GlobalWorkspace


class StreamingLLM:
    """A fake llm that streams exposes ask_stream like the real LocalLLM."""
    def ask_stream(self, prompt, system=None, on_token=None, max_tokens=200, temperature=0.7):
        for tok in ["I ", "hear ", "you."]:
            if on_token:
                on_token(tok)
        return "I hear you."


class BlockingLLM:
    """A fake llm with no streaming only the blocking ask (like older fakes)."""
    def ask(self, prompt, system=None, max_tokens=200, temperature=0.7):
        return "blocking reply"


def _mem(tmp_path):
    return GraphMemory(str(tmp_path / "m.sqlite"), embedder=HashingEmbedder(dim=64))


def test_respond_narrates_a_reply_delta_per_token_when_streaming(tmp_path):
    events = []
    ws = GlobalWorkspace(llm=StreamingLLM(), memory=_mem(tmp_path),
                         narrate=lambda kind, text: events.append((kind, text)))
    reply = ws.process("hello")
    deltas = [text for kind, text in events if kind == "reply_delta"]
    assert deltas == ["I ", "hear ", "you."]
    assert "I hear you." in reply


def test_respond_falls_back_to_blocking_ask_without_streaming(tmp_path):
    events = []
    ws = GlobalWorkspace(llm=BlockingLLM(), memory=_mem(tmp_path),
                         narrate=lambda kind, text: events.append((kind, text)))
    reply = ws.process("hello")
    assert not [e for e in events if e[0] == "reply_delta"]   # no streaming path taken
    assert "blocking reply" in reply
