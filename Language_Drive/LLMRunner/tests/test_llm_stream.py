from Language_Drive.LLMRunner.llm import LocalLLM


class FakeInner:
    """Stands in for llama_cpp.Llama: yields OpenAI-style streaming chunks."""
    def __init__(self, deltas):
        self._deltas = deltas
        self.last_kwargs = None

    def create_chat_completion(self, **kwargs):
        self.last_kwargs = kwargs
        assert kwargs.get("stream") is True
        for d in self._deltas:
            yield {"choices": [{"delta": ({"content": d} if d is not None else {})}]}


def _llm_with(deltas):
    llm = LocalLLM.__new__(LocalLLM)   # skip __init__/model load
    llm._llm = FakeInner(deltas)
    return llm


def test_chat_stream_calls_on_token_per_chunk_and_returns_full_text():
    llm = _llm_with(["Hel", "lo", " world"])
    seen = []
    out = llm.chat_stream([{"role": "user", "content": "hi"}], on_token=seen.append)
    assert seen == ["Hel", "lo", " world"]
    assert out == "Hello world"


def test_chat_stream_skips_empty_deltas_and_strips():
    llm = _llm_with(["  ", None, "answer", ""])   # None => delta with no 'content'
    seen = []
    out = llm.chat_stream([{"role": "user", "content": "hi"}], on_token=seen.append)
    # empty/absent content is not delivered as a token
    assert seen == ["  ", "answer"]
    assert out == "answer"   # leading/trailing whitespace stripped from the joined result


def test_chat_stream_works_without_a_callback():
    llm = _llm_with(["a", "b"])
    assert llm.chat_stream([{"role": "user", "content": "hi"}]) == "ab"


def test_ask_stream_builds_system_and_user_messages():
    llm = _llm_with(["ok"])
    llm.ask_stream("the prompt", system="the system", on_token=lambda t: None)
    msgs = llm._llm.last_kwargs["messages"]
    assert msgs == [
        {"role": "system", "content": "the system"},
        {"role": "user", "content": "the prompt"},
    ]


def test_ask_stream_without_system_sends_only_user():
    llm = _llm_with(["ok"])
    llm.ask_stream("hello", on_token=lambda t: None)
    assert llm._llm.last_kwargs["messages"] == [{"role": "user", "content": "hello"}]
