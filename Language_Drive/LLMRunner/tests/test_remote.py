"""The cortex over the network: llama-server's OpenAI-compatible API, faked
with an httpx MockTransport (no network)."""
import json

import httpx
import pytest

from Language_Drive.LLMRunner import remote
from Language_Drive.LLMRunner.remote import RemoteCortexError, RemoteLLM


def _sse(*chunks):
    lines = [f"data: {json.dumps(c)}\n\n" for c in chunks] + ["data: [DONE]\n\n"]
    return "".join(lines).encode()


def _llm(handler, **kw):
    return RemoteLLM(url="http://legion:8080/", api_key="k3y", transport=httpx.MockTransport(handler), **kw)


def test_chat_sends_openai_payload_with_key_seed_and_no_thinking():
    seen = {}

    def handler(req):
        seen.update(url=str(req.url), auth=req.headers.get("authorization"), body=json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"content": "<think></think>Hello."}}]})

    llm = _llm(handler)
    llm.set_seed(7)
    assert llm.chat([{"role": "user", "content": "hi"}], max_tokens=50) == "Hello."
    assert seen["url"] == "http://legion:8080/v1/chat/completions" and seen["auth"] == "Bearer k3y"
    b = seen["body"]
    assert (b["max_tokens"], b["seed"], b["stream"]) == (50, 7, False)
    assert b["chat_template_kwargs"] == {"enable_thinking": False}


def test_all_system_messages_are_merged_into_one_leading_message():
    """Qwen3.5's chat template raises 'System message must be at the beginning'
    when a second system message follows the first (Alpha sends its persona,
    then recalled context, as two). The cortex client sends exactly one, first."""
    sent = []

    def handler(req):
        sent.append(json.loads(req.content)["messages"])
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    msgs = [{"role": "system", "content": "You are Alpha."},
            {"role": "system", "content": "What you remember: bees."},
            {"role": "user", "content": "hi"},
            {"role": "assistant", "content": "hello"},
            {"role": "system", "content": "Late note."},
            {"role": "user", "content": "bees?"}]
    llm = _llm(handler)
    llm.chat(msgs)
    llm.chat_stream(msgs)
    for m in sent:
        assert [x["role"] for x in m] == ["system", "user", "assistant", "user"]
        assert m[0]["content"] == "You are Alpha.\n\nWhat you remember: bees.\n\nLate note."
    assert msgs[1]["role"] == "system"            # the caller's list is untouched


def test_ask_and_json_ride_on_chat():
    def handler(req):
        return httpx.Response(200, json={"choices": [{"message": {"content": '{"a": 1}'}}]})
    llm = _llm(handler)
    assert llm.ask("q") == '{"a": 1}' and llm.json("q") == {"a": 1}


def test_stream_routes_thinking_and_answer():
    def handler(req):
        assert json.loads(req.content)["chat_template_kwargs"] == {"enable_thinking": True}
        return httpx.Response(200, content=_sse(
            {"choices": [{"delta": {"reasoning_content": "hmm "}}]},
            {"choices": [{"delta": {"content": "Hel"}}]},
            {"choices": [{"delta": {"content": "lo."}}]}))

    tokens, thoughts = [], []
    out = _llm(handler).chat_stream([{"role": "user", "content": "hi"}], think=True,
                                    on_token=tokens.append, on_think=thoughts.append)
    assert out == "Hello." and tokens == ["Hel", "lo."] and thoughts == ["hmm "]


def test_one_retry_then_a_clear_error():
    calls = []

    def flaky(req):
        calls.append(1)
        if len(calls) == 1:
            raise httpx.ConnectError("down")
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}}]})

    assert _llm(flaky).chat([{"role": "user", "content": "hi"}]) == "ok" and len(calls) == 2

    def down(req):
        raise httpx.ConnectError("down")

    with pytest.raises(RemoteCortexError, match="unreachable"):
        _llm(down).chat([{"role": "user", "content": "hi"}])

    def refused(req):
        return httpx.Response(401, text="bad key")

    with pytest.raises(RemoteCortexError, match="401"):
        _llm(refused).chat([{"role": "user", "content": "hi"}])


def test_model_id_and_health():
    def handler(req):
        if req.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "Qwen3.5-9B-Q4_K_M.gguf"}]})
        if req.url.path == "/health":
            return httpx.Response(200, json={"status": "ok"})
        return httpx.Response(404)
    llm = _llm(handler)
    assert llm.model_id == "Qwen3.5-9B-Q4_K_M.gguf" and llm.health() is True


def test_backend_setting_picks_remote(monkeypatch):
    monkeypatch.setattr(remote, "BACKEND", "remote")
    assert isinstance(remote.make_llm(), RemoteLLM)
