"""The OpenAI-compatible cortex adapter: prompted tool mode and bare-JSON tool calls."""
import json

import httpx

from Alpha_Code.instruments.cortex import OpenAICortex, text_tool_calls

TOOLS = [{"type": "function", "function": {
    "name": "read_file", "description": "Read a file.",
    "parameters": {"type": "object", "properties": {"path": {"type": "string"}, "start": {"type": "integer"}},
                   "required": ["path"]}}}]


def _cortex(seen, content, **kw):
    def handler(req):
        seen.append(json.loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": {"role": "assistant", "content": content}}],
                                         "usage": {"prompt_tokens": 1, "completion_tokens": 1}})
    return OpenAICortex(url="http://example.test", api_key="", model="m",
                        transport=httpx.MockTransport(handler), local_kwargs=False, **kw)


def test_bare_json_reply_becomes_tool_calls():
    text, calls = text_tool_calls('{"name": "read_file", "arguments": {"path": "a.py"}}\n'
                                  '{"name": "run_tests", "arguments": {}}')
    assert text == ""
    assert [(c.name, c.arguments) for c in calls] == [("read_file", {"path": "a.py"}), ("run_tests", {})]


def test_prose_that_starts_with_json_is_not_a_tool_call():
    reply = '{"name": "x", "arguments": {}} and then I would explain'
    assert text_tool_calls(reply) == (reply, [])
    assert text_tool_calls('{"answer": 3}') == ('{"answer": 3}', [])


def test_prompted_mode_puts_tools_in_the_text_not_the_api():
    seen = []
    cx = _cortex(seen, '<tool_call>{"name": "read_file", "arguments": {"path": "a.py"}}</tool_call>',
                 tool_mode="prompted")
    msgs = [{"role": "system", "content": "be good"}, {"role": "user", "content": "go"},
            {"role": "assistant", "content": "", "tool_calls": [
                {"id": "t1", "type": "function", "function": {"name": "read_file", "arguments": '{"path": "b.py"}'}}]},
            {"role": "tool", "tool_call_id": "t1", "content": "B"}]
    reply = cx.chat(msgs, TOOLS)
    body = seen[0]
    assert "tools" not in body
    sent = body["messages"]
    assert sent[0]["role"] == "system" and "read_file(path, start?)" in sent[0]["content"]
    assert all(m["role"] != "tool" and "tool_calls" not in m for m in sent)
    assert '<tool_call>{"name": "read_file", "arguments": {"path": "b.py"}}</tool_call>' in sent[2]["content"]
    assert sent[3] == {"role": "user", "content": "Tool result:\nB"}
    assert [(c.name, c.arguments) for c in reply.tool_calls] == [("read_file", {"path": "a.py"})]


def test_native_mode_sends_tools_in_the_api():
    seen = []
    _cortex(seen, "done").chat([{"role": "user", "content": "go"}], TOOLS)
    assert seen[0]["tools"][0]["function"]["name"] == "read_file"


def test_min_reply_tokens_raises_the_budget_floor():
    seen = []
    _cortex(seen, "ok", min_reply_tokens=2048).chat([{"role": "user", "content": "go"}], max_tokens=100)
    assert seen[0]["max_tokens"] == 2048


def test_health_falls_back_to_the_models_list_for_servers_without_health():
    def handler(req):
        if req.url.path == "/health":
            return httpx.Response(404)
        if req.url.path == "/v1/models":
            return httpx.Response(200, json={"data": [{"id": "m"}]})
        return httpx.Response(500)
    cx = OpenAICortex(url="http://example.test", api_key="", transport=httpx.MockTransport(handler))
    assert cx.health() is True


def test_health_is_false_when_nothing_answers():
    cx = OpenAICortex(url="http://example.test", api_key="",
                      transport=httpx.MockTransport(lambda req: httpx.Response(503)))
    assert cx.health() is False
