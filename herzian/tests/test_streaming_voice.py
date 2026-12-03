"""Replies stream as they are written (text and thinking apart); a cortex that cannot see gets images described;
the reasoner's thinking never reaches its answer; voice reads replies the way they should sound."""
import json

import httpx

from herzian.instruments import attachments as A
from herzian.instruments.cortex import OpenAICortex, ThinkSplit, streaming
from herzian.models.backends import strip_thoughts
from herzian.voice import Voice, speakable


def _sse(events):
    return "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"


def test_think_split_routes_thinking_and_hides_tool_calls():
    got = []
    s = ThinkSplit(lambda k, t: got.append((k, t)))
    for piece in ["<thi", "nk>let me see</th", "ink>The answer", " is 4 < 5. ", "<tool_call>{\"name\":"]:
        s.feed(piece)
    text = "".join(t for k, t in got if k == "text")
    assert "".join(t for k, t in got if k == "thinking") == "let me see"
    assert text == "The answer is 4 < 5. " and "tool_call" not in text


def test_openai_streams_text_thinking_and_gathers_tool_calls():
    events = [{"choices": [{"delta": {"reasoning_content": "Think"}}]},
              {"choices": [{"delta": {"reasoning_content": "ing."}}]},
              {"choices": [{"delta": {"content": "Hello"}}]},
              {"choices": [{"delta": {"content": " there."}}]},
              {"choices": [{"delta": {"tool_calls": [{"index": 0, "id": "c1", "function": {"name": "read_file", "arguments": "{\"pa"}}]}}]},
              {"choices": [{"delta": {"tool_calls": [{"index": 0, "function": {"arguments": "th\": \"a.py\"}"}}]}, "finish_reason": "tool_calls"}]},
              {"choices": [], "usage": {"prompt_tokens": 11, "completion_tokens": 7}}]
    seen = {}

    def handler(req):
        seen["body"] = json.loads(req.content)
        return httpx.Response(200, text=_sse(events), headers={"content-type": "text/event-stream"})

    c = OpenAICortex("http://127.0.0.1:9", transport=httpx.MockTransport(handler), local_kwargs=False, tool_mode="native")
    c.plan = object()                                   # no template planning against the mock
    got = []
    with streaming(lambda k, t: got.append((k, t))):
        r = c.chat([{"role": "user", "content": "hi"}], [{"type": "function", "function": {"name": "read_file", "parameters": {}}}])
    assert seen["body"]["stream"] is True
    assert got[0] == ("reset", "")
    assert "".join(t for k, t in got if k == "thinking") == "Thinking."
    assert "".join(t for k, t in got if k == "text") == "Hello there."
    assert r.content == "Hello there." and r.thinking == "Thinking."
    assert r.tool_calls[0].name == "read_file" and r.tool_calls[0].arguments == {"path": "a.py"}
    assert r.usage.prompt_tokens == 11


def test_no_stream_without_a_listener():
    def handler(req):
        assert "stream" not in json.loads(req.content)
        return httpx.Response(200, json={"choices": [{"message": {"content": "ok"}, "finish_reason": "stop"}]})
    c = OpenAICortex("http://127.0.0.1:9", transport=httpx.MockTransport(handler), local_kwargs=False)
    c.plan = object()
    assert c.chat([{"role": "user", "content": "hi"}]).content == "ok"


def test_a_blind_cortex_gets_the_vision_specialists_words():
    A._SEEN.clear()
    msgs = [{"role": "user", "content": [{"type": "text", "text": "what is this?"},
                                         {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]}]
    asked = []
    out = A.describe_images(msgs, lambda url: asked.append(url) or "a red login button")
    assert "a red login button" in out[0]["content"] and "what is this?" in out[0]["content"]
    A.describe_images(msgs, lambda url: asked.append(url) or "again")
    assert len(asked) == 1                              # described once, remembered
    assert "could not be shown" in A.describe_images(
        [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "data:x;base64,BB"}}]}], None)[0]["content"]


def test_the_reasoners_thinking_stays_out_of_its_answer():
    assert strip_thoughts("<think>hmm, 2+2</think>\nIt is 4.") == "It is 4."
    assert strip_thoughts("Answer first <think>cut off by the limit") == "Answer first"


def test_replies_are_read_the_way_they_should_sound():
    said = speakable("## Plan\n- **Fix** the `parser` ([docs](http://x.y))\n```py\nprint(1)\n```\n| a | b |\n|---|---|\nSee https://a.b/c")
    assert said == "Plan. Fix the parser (docs). (the code is on screen). See a link."


def test_voice_reports_what_it_needs(tmp_path, monkeypatch):
    monkeypatch.setattr(Voice, "speak_dir", staticmethod(lambda: str(tmp_path / "s")))
    monkeypatch.setattr(Voice, "hear_dir", staticmethod(lambda: str(tmp_path / "h")))
    v = Voice(lambda e: None, lambda: {"voice.default": "bm_george"})
    st = v.status()
    assert st["speak"] is False and st["hear"] is False and st["default"] == "bm_george"
    assert st["downloadMb"] > 800
    if st["available"]:
        assert any(x["id"] == "af_heart" and x["name"] == "Heart" and x["gender"] == "female" for x in st["voices"])
