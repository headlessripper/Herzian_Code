"""Chat templates chosen per model: fingerprinting, plans, the probe, the book, the adapter, the server flags."""
import os
import struct

import jinja2
import pytest

from herzian.instruments import gguf
from herzian.instruments import templates as T
from herzian.server import runner as R

QWEN3 = ("{%- if tools %}<|im_start|>system\n# Tools\n<tools>{% for t in tools %}{{ t | tojson }}{% endfor %}</tools>"
         "\nreturn <tool_call></tool_call>{% endif %}{% for m in messages %}<|im_start|>{{ m.role }}\n{{ m.content }}"
         "<|im_end|>\n{% endfor %}{% if add_generation_prompt %}<|im_start|>assistant\n"
         "{% if enable_thinking is defined and not enable_thinking %}<think>\n\n</think>\n\n{% endif %}{% endif %}")
QWEN2_NO_TOOLS = ("{% for m in messages %}<|im_start|>{{ m.role }}\n{{ m.content }}<|im_end|>\n{% endfor %}"
                  "{% if add_generation_prompt %}<|im_start|>assistant\n{% endif %}")
LLAMA3 = "{% for m in messages %}<|start_header_id|>{{ m.role }}<|end_header_id|>\n\n{{ m.content }}<|eot_id|>{% endfor %}"
GPT_OSS = "{% for m in messages %}<|start|>{{ m.role }}<|channel|>final<|message|>{{ m.content }}<|end|>{% endfor %}"


def _s(b: str) -> bytes:
    e = b.encode()
    return struct.pack("<Q", len(e)) + e


def write_gguf(path, arch="qwen3", name="Tiny", template=None):
    kvs = [("general.architecture", 8, _s(arch)), ("general.name", 8, _s(name)),
           (f"{arch}.block_count", 4, struct.pack("<I", 4)), (f"{arch}.context_length", 4, struct.pack("<I", 4096))]
    if template is not None:
        kvs.append(("tokenizer.chat_template", 8, _s(template)))
    body = b"GGUF" + struct.pack("<IQQ", 3, 0, len(kvs))
    for k, t, v in kvs:
        body += _s(k) + struct.pack("<I", t) + v
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as f:
        f.write(body + b"\0" * 256)
    return path


# ---- fingerprints ---------------------------------------------------------------------------------------------------
@pytest.mark.parametrize("tmpl,fam,tools,thinking", [
    (QWEN3, "qwen3", True, True), (QWEN2_NO_TOOLS, "chatml", False, False), (LLAMA3, "llama3", False, False),
    (GPT_OSS, "gpt-oss", False, True), ("[gMASK]<sop>{{ x }}", "glm", False, False),
    ("<start_of_turn>user", "gemma", False, False), ("[INST] {{ m }} [/INST]", "mistral", False, False),
])
def test_a_template_is_recognised_by_its_family(tmpl, fam, tools, thinking):
    fp = T.fingerprint(tmpl)
    assert (fp.family, fp.tools, fp.thinking, fp.source) == (fam, tools, thinking, "template")


def test_without_a_template_the_name_decides():
    assert T.fingerprint("", "gemma3", "Gemma 3 4B").family == "gemma"
    assert T.fingerprint("", "", "mystery-model").family == "unknown"
    hosted = T.from_name("meta-llama-3.1-8b-instruct")
    assert hosted.family == "llama3" and hosted.tools and not hosted.has_template


def test_props_capabilities_override_the_text_guess():
    fp = T.from_props({"chat_template": QWEN2_NO_TOOLS, "chat_template_caps": {"supports_tool_calls": True},
                       "model_path": "/m/qwen2.5-7b.gguf"})
    assert fp.family == "chatml" and fp.tools


# ---- plans ----------------------------------------------------------------------------------------------------------
def test_a_template_that_renders_tools_is_kept_with_native_tools_and_thinking_off():
    plans = T.candidates(T.fingerprint(QWEN3))
    assert plans[0].source == "embedded" and plans[0].tool_mode == "native"
    assert plans[0].kwargs == {"enable_thinking": False} and plans[0].reasoning == "deepseek"
    assert plans[0].server_args() == ["--jinja", "--reasoning-format", "deepseek"]


def test_a_chatml_template_without_tools_gets_herzians_tool_template():
    plans = T.candidates(T.fingerprint(QWEN2_NO_TOOLS))
    assert plans[0].source == "file" and plans[0].template == T.CHATML_TOOLS and plans[0].tool_mode == "native"
    assert plans[0].server_args()[:3] == ["--jinja", "--chat-template-file", T.CHATML_TOOLS]
    assert [p.key() for p in plans].count(plans[0].key()) == 1


def test_a_model_with_no_template_falls_back_to_the_builtin():
    plans = T.candidates(T.fingerprint("", "llama", "Llama 3"))
    assert plans[0].source == "builtin" and plans[0].template == "llama3" and plans[0].tool_mode == "prompted"
    assert plans[0].server_args()[:2] == ["--chat-template", "llama3"]


def test_a_hosted_endpoint_starts_with_native_tools():
    plans = T.candidates(T.from_name("gpt-4o-mini"))
    assert plans[0].source == "embedded" and plans[0].tool_mode == "native"


def test_gpt_oss_turns_reasoning_down_with_the_chosen_effort():
    p = T.candidates(T.fingerprint(GPT_OSS), "medium")[0]
    assert p.kwargs == {"reasoning_effort": "medium"} and "--reasoning-format" not in p.server_args()


def test_plans_round_trip():
    p = T.candidates(T.fingerprint(QWEN3))[0]
    assert T.TemplatePlan.from_dict(p.to_dict()) == p


# ---- the bundled template renders -----------------------------------------------------------------------------------
def test_the_bundled_chatml_tools_template_renders_tools_calls_and_results():
    with open(T.CHATML_TOOLS, encoding="utf-8") as f:
        env = jinja2.Environment()
        env.filters["tojson"] = lambda x: __import__("json").dumps(x)
        tmpl = env.from_string(f.read())
    out = tmpl.render(tools=[T.PROBE_TOOL], add_generation_prompt=True, messages=[
        {"role": "system", "content": "Be brief."}, {"role": "user", "content": "read a.py"},
        {"role": "assistant", "content": "", "tool_calls": [{"function": {"name": "read_file", "arguments": {"path": "a.py"}}}]},
        {"role": "tool", "content": "print(1)"}])
    assert out.startswith("<|im_start|>system\nBe brief.\n\n# Tools") and '"name": "read_file"' in out
    assert '<tool_call>\n{"name": "read_file", "arguments": {"path": "a.py"}}\n</tool_call>' in out
    assert "<tool_response>\nprint(1)\n</tool_response>" in out and out.endswith("<|im_start|>assistant\n")


# ---- the header ---------------------------------------------------------------------------------------------------
def test_the_embedded_template_is_read_whole_from_the_header(tmp_path):
    long = QWEN3 + "{# " + "x" * 5000 + " #}"
    p = write_gguf(str(tmp_path / "m" / "Qwen3-4B-Q4_K_M.gguf"), template=long)
    assert gguf.read(p, keep=("tokenizer.chat_template",))["tokenizer.chat_template"] == long
    fp, meta = T.from_gguf(p)
    assert fp.family == "qwen3" and fp.tools and meta["general.architecture"] == "qwen3"


# ---- the probe --------------------------------------------------------------------------------------------------------
class Call:
    def __init__(self, name, args, error=None):
        self.name, self.arguments, self.error = name, args, error


class Reply:
    def __init__(self, content="", calls=()):
        self.content, self.tool_calls = content, list(calls)


class FakeCortex:
    def __init__(self, chat="ready", call=Call("read_file", {"path": "src/app.py"}), fail=None):
        self.tool_mode, self.template_kwargs, self.plan, self.last_raw = "native", None, None, ""
        self.model_id, self.template_key = "fake", "fake:1"
        self._chat, self._call, self._fail = chat, call, fail

    def chat(self, messages, tools=None, max_tokens=0):
        if self._fail:
            raise self._fail
        self.last_raw = self._chat
        return Reply(self._chat, [self._call] if tools and self._call else [])


def test_the_probe_passes_a_clean_model_and_applies_the_plan():
    cx = FakeCortex()
    plan = T.candidates(T.fingerprint(QWEN3))[0]
    res = T.probe(cx, plan)
    assert res["ok"] and cx.plan is plan and cx.template_kwargs == {"enable_thinking": False}


def test_the_probe_fails_on_leaked_control_tokens_or_a_bad_call():
    plan = T.candidates(T.fingerprint(QWEN3))[0]
    assert T.probe(FakeCortex(chat="ready<|im_end|><|im_start|>user"), plan)["leak"] == "<|im_start|>"
    assert T.probe(FakeCortex(call=Call("read_file", {}, None)), plan)["ok"] is False
    assert T.probe(FakeCortex(call=None), plan)["ok"] is False


def test_a_server_that_does_not_answer_gives_no_verdict(tmp_path):
    from herzian.instruments.cortex import CortexError
    plan = T.candidates(T.fingerprint(QWEN3))[0]
    res = T.probe(FakeCortex(fail=CortexError("down")), plan)
    assert res["ok"] is None
    book = T.TemplateBook(str(tmp_path / "book.json"))
    book.record("k", plan, res)
    assert book.entry("k") == {}


# ---- the book -------------------------------------------------------------------------------------------------------
def test_the_book_puts_what_worked_first_and_what_failed_last(tmp_path):
    path = str(tmp_path / "book.json")
    fp = T.fingerprint(QWEN2_NO_TOOLS)
    first, *rest = T.candidates(fp)
    book = T.TemplateBook(path)
    book.record("m", first, {"ok": False})
    order = book.choose("m", fp)
    assert order[-1].key() == first.key()
    book.record("m", rest[0], {"ok": True})
    again = T.TemplateBook(path)                       # survives a restart
    assert again.choose("m", fp)[0].key() == rest[0].key()
    again.record("m", rest[0], {"ok": False})          # a plan that stops working loses its place
    assert again.known_good("m") is None


def test_repeated_malformed_native_calls_move_the_model_to_prompted_tools(tmp_path, monkeypatch):
    monkeypatch.setattr(T, "BOOK", T.TemplateBook(str(tmp_path / "book.json")))
    cx = FakeCortex()
    T.apply(cx, T.candidates(T.fingerprint(QWEN3))[0])
    ad = T.Adapter()
    bad = [Call(None, None, "unparsable call")]
    ad.observe(cx, True, [Call("read_file", {"path": "x"})])
    ad.observe(cx, True, [Call(None, None, "cut off at the token limit")])     # truncation is not the template's fault
    for _ in range(int(T.ADAPT_BAD) - 1):
        ad.observe(cx, True, bad)
    assert cx.tool_mode == "native"
    ad.observe(cx, True, bad)
    assert cx.tool_mode == "prompted" and T.BOOK.known_good("fake:1").tool_mode == "prompted"
    assert T.BOOK.entry("fake:1")["demoted"]


# ---- the server flags ----------------------------------------------------------------------------------------------
def test_the_runner_command_loads_the_plan_and_the_persons_thinking_choice_wins():
    plan = T.candidates(T.fingerprint(QWEN2_NO_TOOLS))[0]
    cmd = R.command(["llama-server"], "/m/x.gguf", {}, plan=plan)
    j = " ".join(cmd)
    assert f"--jinja --chat-template-file {T.CHATML_TOOLS}" in j
    mine = " ".join(R.command(["llama-server"], "/m/x.gguf", {"reasoning": "none"}, plan=T.candidates(T.fingerprint(QWEN3))[0]))
    assert mine.count("--reasoning-format") == 1 and "--reasoning-format none" in mine
    builtin = R.command(["llama-server"], "/m/x.gguf", {}, plan=T.candidates(T.fingerprint("", "llama", "x"))[0])
    assert "--chat-template" in builtin and "--jinja" not in builtin


def test_the_cortex_server_picks_the_template_from_the_model_file(tmp_path):
    from tools import cortex_server as C
    p = write_gguf(str(tmp_path / "Qwen2.5-7B.gguf"), arch="qwen2", template=QWEN2_NO_TOOLS)
    args, why = C.template_args(p, "auto")
    assert args[:3] == ["--jinja", "--chat-template-file", T.CHATML_TOOLS] and why.startswith("chatml")
    assert C.template_args(p, "llama3")[0] == ["--chat-template", "llama3"]
    assert C.template_args(str(tmp_path / "missing.gguf"))[0] == C.DEFAULT_TEMPLATE_ARGS
    cmd = C.build_command(exe="s", model=p, host="127.0.0.1", port=1, context=8, gpu_layers=0, api_key="", template=args)
    assert "--chat-template-file" in cmd and cmd.count("--jinja") == 1
