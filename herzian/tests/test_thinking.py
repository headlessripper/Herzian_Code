"""A model's reasoning is kept for the person to read (never mixed into its reply), and thinking is switched on only
when they ask for it."""
import httpx

from herzian.instruments.cortex import OpenAICortex, clean_reply, thoughts_in


def test_think_blocks_are_split_from_the_reply():
    raw = "<think>The folder has two files.\nList them.</think>\n\nIt holds a.txt and b.py."
    assert thoughts_in(raw) == "The folder has two files.\nList them."
    assert clean_reply(raw) == "It holds a.txt and b.py."
    assert thoughts_in("plain answer") == ""


def _cortex(seen, reply):
    def handler(req):
        seen.append(__import__("json").loads(req.content))
        return httpx.Response(200, json={"choices": [{"message": reply, "finish_reason": "stop"}], "usage": {}})
    c = OpenAICortex(url="http://x", model="m")
    c._http = httpx.Client(transport=httpx.MockTransport(handler), base_url="http://x")
    c.local_kwargs, c.template_kwargs = True, None
    return c


def test_reasoning_content_comes_back_and_thinking_follows_the_switch():
    seen = []
    c = _cortex(seen, {"content": "Done.", "reasoning_content": "First check the tests."})
    r = c.chat([{"role": "user", "content": "go"}])
    assert r.content == "Done." and r.thinking == "First check the tests."
    assert seen[-1]["chat_template_kwargs"]["enable_thinking"] is False
    c.think = True
    c.chat([{"role": "user", "content": "go"}])
    assert seen[-1]["chat_template_kwargs"]["enable_thinking"] is True
