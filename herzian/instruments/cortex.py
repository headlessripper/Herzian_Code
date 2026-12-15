"""Cortex adapters: the connected models Alpha thinks with.

Four provider types cover every place a person can bring a model from:
  openai     any OpenAI-compatible endpoint (OpenAI, OpenRouter, Groq, Together, DeepSeek,
             Mistral, Fireworks, xAI, Perplexity, Cerebras, Ollama, LM Studio, llama-server,
             vLLM, ... see PRESETS)
  anthropic  Claude, through the official SDK
  google     Gemini, over its REST API
  custom     an OpenAI-compatible endpoint at any URL

Every adapter speaks one internal message format (OpenAI chat: system / user /
assistant with tool_calls / tool) and returns a CortexReply, so the organs never
know which provider is connected."""
from __future__ import annotations

import contextlib
import json
import logging
import re
import threading
import uuid
from dataclasses import dataclass, field

from Core.config import setting

# The llama-server cortex (moved here from the retired Language_Drive).
URL = setting("ALPHA_LLM_URL", "http://127.0.0.1:8080", "Base URL of the llama-server cortex (backend remote).")
API_KEY = setting("ALPHA_LLM_API_KEY", "", "API key for the llama-server cortex; keep it in .env.local.")
TIMEOUT_S = setting("ALPHA_LLM_TIMEOUT_S", 300.0, "Seconds to wait for the remote cortex.")


def _one_system_first(messages):
    """Fold every system message into a single leading one: newer chat templates (Qwen3.5) refuse a
    second system message."""
    system = [m.get("content") or "" for m in messages if m.get("role") == "system"]
    rest = [m for m in messages if m.get("role") != "system"]
    return ([{"role": "system", "content": "\n\n".join(s for s in system if s)}] if system else []) + rest

MAX_TOKENS = setting("HERZIAN_MAX_TOKENS", 0, "Reply token budget per cortex call in Herzian Code; 0 = all the room the context window has free, up to HERZIAN_REPLY_CAP.")
REPLY_CAP = setting("HERZIAN_REPLY_CAP", 16384, "Most tokens one cortex reply may use when HERZIAN_MAX_TOKENS is 0 (a whole file in one tool call must fit).")
TEMPERATURE = setting("HERZIAN_TEMPERATURE", 0.2, "Sampling temperature for Herzian Code's cortex calls.")
TOOL_MODE = setting("HERZIAN_TOOL_MODE", "auto",
                    "How the OpenAI-compatible cortex gets tools: auto (chosen per model from its chat template), native (in the API) or prompted (in the text).")
MIN_REPLY_TOKENS = setting("HERZIAN_MIN_REPLY_TOKENS", 0,
                           "Floor on the reply token budget, for reasoning models that think before they answer.")
ANTHROPIC_MODEL = setting("HERZIAN_ANTHROPIC_MODEL", "claude-opus-5-5",
                          "Default Claude model when the person connects an Anthropic key.")
GOOGLE_MODEL = setting("HERZIAN_GOOGLE_MODEL", "gemini-2.5-pro",
                       "Default Gemini model when the person connects a Google key.")
GOOGLE_URL = setting("HERZIAN_GOOGLE_URL", "https://generativelanguage.googleapis.com/v1beta",
                     "Base URL of the Gemini REST API.")

REASONING_EFFORT = setting("HERZIAN_REASONING_EFFORT", "low", "Reasoning effort asked of local models that take one (gpt-oss): low, medium or high.")
DEFAULT_WINDOW = setting("HERZIAN_DEFAULT_CONTEXT", 32768, "Context window assumed when a model does not say its own.")
TEMPLATE_AUTO = setting("HERZIAN_TEMPLATE_AUTO", True,
                        "Pick each model's chat template, tool protocol and thinking switch automatically (instruments/templates.py).")

log = logging.getLogger("alpha.code.cortex")

# Known context windows (tokens) by model-name fragment, longest match first; used when the server does not say.
WINDOWS: list[tuple[str, int]] = [
    ("claude", 200000), ("gemini", 1000000), ("gpt-5", 400000), ("gpt-4.1", 1000000), ("gpt-4o", 128000),
    ("o3", 200000), ("o4", 200000), ("gpt-oss", 131072), ("grok", 256000), ("deepseek", 128000),
    ("mistral-large", 128000), ("codestral", 256000), ("qwen3", 131072), ("qwen2.5", 32768), ("llama-3", 131072),
    ("llama3", 131072), ("kimi", 256000), ("glm", 128000),
]


def known_window(model: str) -> int:
    m = (model or "").lower()
    for frag, n in WINDOWS:
        if frag in m:
            return n
    return 0

# Where people bring models from. Every one of these speaks the OpenAI API.
PRESETS: dict[str, dict] = {
    "llama-server": {"url": URL, "label": "llama-server (local)", "local": True},
    "ollama": {"url": "http://127.0.0.1:11434/v1", "label": "Ollama (local)", "local": True},
    "lmstudio": {"url": "http://127.0.0.1:1234/v1", "label": "LM Studio (local)", "local": True},
    "vllm": {"url": "http://127.0.0.1:8000/v1", "label": "vLLM (local)", "local": True},
    "openai": {"url": "https://api.openai.com/v1", "label": "OpenAI"},
    "openrouter": {"url": "https://openrouter.ai/api/v1", "label": "OpenRouter"},
    "groq": {"url": "https://api.groq.com/openai/v1", "label": "Groq"},
    "together": {"url": "https://api.together.xyz/v1", "label": "Together"},
    "deepseek": {"url": "https://api.deepseek.com/v1", "label": "DeepSeek"},
    "mistral": {"url": "https://api.mistral.ai/v1", "label": "Mistral"},
    "fireworks": {"url": "https://api.fireworks.ai/inference/v1", "label": "Fireworks"},
    "xai": {"url": "https://api.x.ai/v1", "label": "xAI"},
    "perplexity": {"url": "https://api.perplexity.ai", "label": "Perplexity"},
    "cerebras": {"url": "https://api.cerebras.ai/v1", "label": "Cerebras"},
    "deepinfra": {"url": "https://api.deepinfra.com/v1/openai", "label": "DeepInfra"},
    "nvidia": {"url": "https://integrate.api.nvidia.com/v1", "label": "NVIDIA NIM"},
    "azure": {"url": "", "label": "Azure OpenAI (your endpoint)"},
    "huggingface": {"url": "https://router.huggingface.co/v1", "label": "Hugging Face"},
    "moonshot": {"url": "https://api.moonshot.ai/v1", "label": "Moonshot"},
    "qwen": {"url": "https://dashscope-intl.aliyuncs.com/compatible-mode/v1", "label": "Qwen (DashScope)"},
    "sambanova": {"url": "https://api.sambanova.ai/v1", "label": "SambaNova"},
    "opencode": {"url": "http://127.0.0.1:4096/v1", "label": "OpenCode (local)", "local": True},
}


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict
    error: str | None = None


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    calls: int = 0

    @property
    def total(self) -> int:
        return self.prompt_tokens + self.completion_tokens

    def add(self, other: "Usage") -> None:
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.calls += other.calls

    def to_dict(self) -> dict:
        return {"prompt_tokens": self.prompt_tokens, "completion_tokens": self.completion_tokens,
                "calls": self.calls}


@dataclass
class CortexReply:
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Usage = field(default_factory=Usage)
    thinking: str = ""                  # the model's reasoning before its reply, when it thought out loud
    cut: bool = False                   # the reply hit its token limit (a tool call in it may be unfinished)


class CortexError(RuntimeError):
    """The cortex could not answer. `down` is True when it is unreachable (retry later),
    False when it refused the request."""

    def __init__(self, message: str, down: bool = False):
        super().__init__(message)
        self.down = down


def _cut_name(content: str) -> str:
    m = re.search(r'"name"\s*:\s*"([^"]+)"', content.split("<tool_call>")[-1])
    return m.group(1) if m else ""


# A server's refusal of tools in the API (as opposed to any other bad request).
_NO_TOOLS = re.compile(r"(?i)\btools?\b.{0,80}(?:not supported|unsupported|requires? --jinja|not enabled|disabled|invalid)|"
                       r"tool_choice|--jinja|function.?calling.{0,40}(?:not|un)supported|does not support (?:tools|function)")
_TEXT_CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)


def _args(raw) -> tuple[dict, str | None]:
    if isinstance(raw, dict):
        return raw, None
    try:
        v = json.loads(raw or "{}")
        return (v, None) if isinstance(v, dict) else ({}, "arguments are not an object")
    except (TypeError, ValueError) as e:
        return {}, f"arguments are not valid JSON: {e}"


def cut_off(calls: list, limit: int) -> list:
    """A reply that hit the token limit leaves its last tool call's arguments unfinished. Say so, and how to
    get round it, instead of the bare JSON error (which a model only repeats)."""
    why = (f"your reply was cut off at the {limit}-token limit before these arguments ended, so nothing was done. "
           "Write a big file in parts: write_file with the first part, then append_file for each next part "
           "(each part well under the limit), or use edit_file for small changes")
    for c in calls:
        if c.error and "not valid JSON" in c.error:
            c.error = why
    return calls


_THINK = re.compile(r"<think>.*?</think>\s*", re.DOTALL)
_HARMONY_CALL = re.compile(r"to=functions\.([A-Za-z0-9_.:-]+)[^<]*?(?:<\|constrain\|>\s*\w+\s*)?<\|message\|>(.*?)(?:<\|call\|>|<\|end\|>|$)",
                           re.DOTALL)
_HARMONY_FINAL = re.compile(r"<\|channel\|>\s*final\s*<\|message\|>(.*?)(?:<\|return\|>|<\|end\|>|$)", re.DOTALL)


_live = threading.local()


@contextlib.contextmanager
def streaming(sink):
    """While inside, a chat on this thread streams its reply as it is written: sink(kind, piece) with kind "text" or
    "thinking", and ("reset", "") as each call starts. Only this thread: agents and judges on others stay quiet."""
    prev = getattr(_live, "sink", None)
    _live.sink = sink
    try:
        yield
    finally:
        _live.sink = prev


def live_sink():
    return getattr(_live, "sink", None)


_HIDE_TAG = re.compile(r"<\|?\s*/?\s*(tool_call|tool_calls|function|tool|channel|start|im_start|\|)", re.I)


class ThinkSplit:
    """Streamed content routed as it arrives: <think>...</think> to thinking, the rest to text. From a tool-call or
    template tag on, nothing more is shown (the finished turn says what the model meant)."""

    def __init__(self, sink):
        self.sink, self.buf, self.mode = sink, "", "text"

    def feed(self, piece: str) -> None:
        self.buf += piece
        while self.buf and self.mode != "hidden":
            i = self.buf.find("<")
            if i < 0:
                self._out(self.buf)
                self.buf = ""
                return
            if i:
                self._out(self.buf[:i])
                self.buf = self.buf[i:]
            if len(self.buf) > 1 and not re.match(r"[A-Za-z/|!]", self.buf[1]):
                self._out("<")                              # a less-than sign, not a tag
                self.buf = self.buf[1:]
                continue
            j = self.buf.find(">")
            k = self.buf.find("<", 1)
            if 0 < k < (j if j >= 0 else len(self.buf)):    # another '<' before this one closes: not a tag
                self._out(self.buf[:k])
                self.buf = self.buf[k:]
                continue
            if j < 0:
                if len(self.buf) <= 40:
                    return                                   # maybe a tag still arriving
                self._out(self.buf[0])
                self.buf = self.buf[1:]
                continue
            tag = self.buf[:j + 1]
            if tag == "<think>":
                self.mode = "think"
            elif tag == "</think>":
                self.mode = "text"
            elif self.mode == "text" and _HIDE_TAG.match(tag):
                self.mode = "hidden"
                self.buf = ""
                return
            else:
                self._out(tag)
            self.buf = self.buf[j + 1:]

    def _out(self, s: str) -> None:
        if s:
            self.sink("thinking" if self.mode == "think" else "text", s)


def thoughts_in(content: str) -> str:
    """The reasoning a model wrote inside <think> blocks (or before a lone </think>), for showing to the person."""
    found = [x.strip() for x in re.findall(r"<think>(.*?)</think>", content or "", re.DOTALL)]
    if not found and "</think>" in (content or ""):
        found = [content.split("</think>", 1)[0].replace("<think>", "").strip()]
    return "\n\n".join(x for x in found if x)


def clean_reply(content: str) -> str:
    """A reply without the model's private reasoning: <think> blocks (Qwen, DeepSeek) and the analysis channel of
    the harmony format (gpt-oss) when the server left them in."""
    text = _THINK.sub("", content or "")
    if "<|channel|>" in text or "<|message|>" in text:
        m = _HARMONY_FINAL.search(text)
        if m:
            return m.group(1).strip()
        text = re.sub(r"<\|channel\|>\s*analysis\s*<\|message\|>.*?(?:<\|end\|>|$)", "", text, flags=re.DOTALL)
        text = re.sub(r"<\|start\|>\s*assistant|<\|channel\|>\s*(?:commentary|final|analysis)", "", text)
        text = re.sub(r"<\|[a-z_]+\|>", " ", text)
        text = re.sub(r"^\s*(analysis|commentary|final)\b", "", text)
    if "</think>" in text:                      # a template that opened <think> before the reply began
        text = text.split("</think>", 1)[1]
    return text.strip()


def harmony_calls(content: str) -> tuple[str, list[ToolCall]]:
    """Tool calls gpt-oss wrote in its own (harmony) format, when the server did not turn them into tool_calls:
    `<|channel|>commentary to=functions.NAME <|constrain|>json<|message|>{...}<|call|>`."""
    if "to=functions." not in (content or ""):
        return content, []
    calls = []
    for m in _HARMONY_CALL.finditer(content):
        args, err = _args(m.group(2).strip())
        calls.append(ToolCall("h" + uuid.uuid4().hex[:8], m.group(1), args, err))
    return (clean_reply(_HARMONY_CALL.sub("", content)), calls) if calls else (content, [])


def text_tool_calls(content: str) -> tuple[str, list[ToolCall]]:
    """Recover tool calls a model wrote as text (<tool_call>{...}</tool_call>, or gpt-oss harmony)."""
    content, hc = harmony_calls(content)
    if hc:
        return content, hc
    calls = []
    for m in _TEXT_CALL.finditer(content or ""):
        try:
            d = json.loads(m.group(1))
        except ValueError:
            continue
        if isinstance(d, dict) and d.get("name"):
            args, err = _args(d.get("arguments", {}))
            calls.append(ToolCall("t" + uuid.uuid4().hex[:8], str(d["name"]), args, err))
    if calls:
        return _TEXT_CALL.sub("", content).strip(), calls
    return _bare_calls(content)


def _bare_calls(content: str) -> tuple[str, list[ToolCall]]:
    """A reply that is nothing but tool-call JSON objects ({"name":..., "arguments":...}),
    one after another: what a model writes when the server hides its tool-call tags."""
    text = (content or "").strip()
    if not text.startswith("{"):
        return content, []
    dec, i, calls = json.JSONDecoder(), 0, []
    while i < len(text):
        try:
            d, end = dec.raw_decode(text, i)
        except ValueError:
            return content, []
        if not (isinstance(d, dict) and isinstance(d.get("name"), str) and "arguments" in d):
            return content, []
        args, err = _args(d["arguments"])
        calls.append(ToolCall("t" + uuid.uuid4().hex[:8], d["name"], args, err))
        i = end
        while i < len(text) and text[i] in " \n\r\t,":
            i += 1
    return "", calls


BLIND_MODELS: set[str] = set()          # "provider:model" that cannot take images (they refused one)


class Cortex:
    """A connected model. Subclasses implement `_chat`."""
    provider = "base"

    def __init__(self):
        self.seed: int | None = None

    think = False                       # let a thinking model reason before it answers (Settings > Code, or the Think chip)
    see = None                          # describes an image (data URL) in words, for a cortex that cannot see: the vision specialist

    @property
    def blind(self) -> bool:
        """This model refused images once (or is known not to see): describe them up front from then on. Kept per
        provider and model for the life of the backend, so every new Cortex object for it knows at once."""
        return self.__dict__.get("_blind", False) or f"{self.provider}:{self.model_id}" in BLIND_MODELS

    @blind.setter
    def blind(self, value: bool) -> None:
        self.__dict__["_blind"] = bool(value)
        if value:
            BLIND_MODELS.add(f"{self.provider}:{self.model_id}")

    @property
    def model_id(self) -> str:
        return "unknown"

    def health(self) -> bool:
        return True

    def context_window(self) -> int:
        """Tokens the model can hold at once (prompt + reply)."""
        return known_window(self.model_id) or int(DEFAULT_WINDOW)

    def chat(self, messages: list[dict], tools: list[dict] | None = None,
             max_tokens: int = MAX_TOKENS, temperature: float = TEMPERATURE) -> CortexReply:
        from .attachments import describe_images, has_images
        if not max_tokens or int(max_tokens) <= 0:           # no fixed cap: as much as the reply may use
            max_tokens = int(REPLY_CAP)
        sink = live_sink()
        if sink is not None:
            sink("reset", "")
        if self.blind and has_images(messages):
            return self._chat(describe_images(messages, self.see), tools, max_tokens, temperature)
        try:
            return self._chat(messages, tools, max_tokens, temperature)
        except CortexError as e:
            said = str(e).lower()
            if not has_images(messages) or not any(w in said for w in ("image", "mmproj", "multimodal", "vision", "content type",
                                                                       "image_url", "unsupported content")):
                raise
            # a model without vision refused the images: the vision specialist puts them into words for it
            self.blind = True
            return self._chat(describe_images(messages, self.see), tools, max_tokens, temperature)

    def _chat(self, messages, tools, max_tokens, temperature) -> CortexReply:
        raise NotImplementedError


def _parts(content) -> list[dict]:
    if isinstance(content, list):
        return list(content)
    return [{"type": "text", "text": content}] if content else []


def _join(a, b):
    """Two message contents as one: text stays text; with an image either side, a list of parts."""
    if isinstance(a, list) or isinstance(b, list):
        return _parts(a) + [{"type": "text", "text": "\n\n"}] + _parts(b)
    return (a or "") + "\n\n" + (b or "")


def _data_url(url: str) -> tuple[str, str]:
    head, _, data = url.partition(",")
    return (head[5:].split(";")[0] or "image/png"), data


def _merge_roles(messages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for m in messages:
        if out and out[-1]["role"] == m["role"] and m["role"] != "system":
            out[-1] = {"role": m["role"], "content": _join(out[-1]["content"], m["content"])}
        else:
            out.append({"role": m["role"], "content": m.get("content") or ""})
    return out


def prompted(messages: list[dict], tools: list[dict]) -> list[dict]:
    """The conversation rewritten for a model whose chat template drops tool
    definitions: tools are listed in the system message, past calls are written as
    <tool_call> text and tool results come back as user messages."""
    lines = []
    for t in tools:
        f = t["function"]
        params = ", ".join(f"{k}" + ("" if k in f["parameters"].get("required", []) else "?")
                           for k in f["parameters"].get("properties", {}))
        lines.append(f"- {f['name']}({params}): {f['description']}")
    guide = ("You can use these tools:\n" + "\n".join(lines) +
             "\n\nTo use a tool, reply with one block and nothing after it:\n"
             '<tool_call>{"name": "tool_name", "arguments": {"param": "value"}}</tool_call>\n'
             "You will get the result in the next message. When you are done, reply without a tool call.")
    out, seen_system = [], False
    for m in messages:
        role, content = m.get("role"), m.get("content") or ""
        if role == "system":
            out.append({"role": "system", "content": content + "\n\n" + guide})
            seen_system = True
        elif role == "assistant" and m.get("tool_calls"):
            calls = "".join(f'\n<tool_call>{{"name": "{c["function"]["name"]}", "arguments": {c["function"]["arguments"]}}}</tool_call>'
                            for c in m["tool_calls"])
            out.append({"role": "assistant", "content": (content + calls).strip()})
        elif role == "tool":
            out.append({"role": "user", "content": "Tool result:\n" + (content if isinstance(content, str) else str(content))})
        else:
            out.append({"role": role, "content": content})
    if not seen_system:
        out.insert(0, {"role": "system", "content": guide})
    return _merge_roles(out)


class OpenAICortex(Cortex):
    """Any OpenAI-compatible endpoint, including the Legion's llama-server.
    tool_mode "native" sends tools in the API; "prompted" writes them into the
    conversation, for models whose chat template drops them."""
    provider = "openai"

    def __init__(self, url: str = URL, api_key: str = API_KEY, model: str | None = None,
                 timeout: float = TIMEOUT_S, transport=None, local_kwargs: bool | None = None,
                 tool_mode: str = TOOL_MODE, min_reply_tokens: int = MIN_REPLY_TOKENS):
        super().__init__()
        import httpx
        if tool_mode not in ("auto", "native", "prompted"):
            raise ValueError(f"unknown tool mode {tool_mode}")
        self.tools_pinned = tool_mode != "auto"          # a mode chosen by the person is never replaced by a plan
        self.negotiated = ""                             # what capability negotiation changed, for the person
        self.tool_mode = "native" if tool_mode == "auto" else tool_mode
        self.min_reply_tokens = int(min_reply_tokens)    # reasoning models think before they answer
        self.url = url.rstrip("/")
        self.model = model
        self._model_id = model
        # llama-server takes chat_template_kwargs (thinking off); hosted APIs may reject unknown keys.
        self.local_kwargs = (("127.0.0.1" in self.url or "localhost" in self.url or ":8080" in self.url)
                             if local_kwargs is None else local_kwargs)
        self.template_kwargs: dict | None = None     # set by a template plan; None = the generic switches
        self.plan = None                             # templates.TemplatePlan in force
        self.template_key = ""
        self.last_raw = ""                           # the last reply before cleaning (template probes read it)
        from .templates import Adapter
        self._adapter = Adapter()
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self._http = httpx.Client(base_url=self.url, headers=headers, timeout=timeout, transport=transport)

    def _path(self, p: str) -> str:
        # llama-server serves /v1/...; presets already end in /v1
        return p if not self.url.endswith("/v1") else p.replace("/v1", "", 1)

    @property
    def model_id(self) -> str:
        if self._model_id is None:
            try:
                data = self._http.get(self._path("/v1/models")).json()
                self._model_id = str((data.get("data") or [{}])[0].get("id") or "") or None
            except Exception:
                pass
        return self._model_id or f"openai:{self.url}"

    def health(self) -> bool:
        # llama-server answers /health; other OpenAI-compatible servers (Ollama) only the models list
        for p in (("/health", "/v1/models") if not self.url.endswith("/v1") else ("/models",)):
            try:
                if self._http.get(p).status_code == 200:
                    return True
            except Exception:
                continue
        return False

    def context_window(self) -> int:
        """llama-server says its own (per slot) at /props; others by model name."""
        if getattr(self, "_window", None):
            return self._window
        n = 0
        if self.local_kwargs:
            try:
                d = self._http.get(self._path("/props"), timeout=3).json()
                g = d.get("default_generation_settings") or {}
                n = int(g.get("n_ctx") or d.get("n_ctx") or 0)
            except Exception:
                n = 0
        self._window = n or known_window(self.model_id) or int(DEFAULT_WINDOW)
        return self._window

    def props(self) -> dict:
        """What a llama-server says about itself (template, capabilities, model path); {} elsewhere."""
        if not self.local_kwargs:
            return {}
        try:
            r = self._http.get(self._path("/props"), timeout=5)
            return r.json() if r.status_code == 200 else {}
        except Exception:
            return {}

    def auto_plan(self) -> None:
        """Choose how to talk to this model the first time it is used: from what llama-server says it loaded,
        else from the model's name; the plan that worked before for this model wins."""
        from . import templates as T
        if self.plan is not None or not TEMPLATE_AUTO:
            return
        props = self.props()
        if props:
            fp = T.from_props(props, self.model_id)
            self.template_key = T.model_key(props.get("model_path") or self.model_id)
        else:
            fp = T.from_name(self.model_id)
            self.template_key = T.model_key(self.model_id)
        plans = T.BOOK.choose(self.template_key, fp, REASONING_EFFORT)
        if props:   # only plans the running server can honour: its template is fixed, the client picks the rest
            loaded = "embedded" if not (props.get("chat_template") or "").startswith("{#- Herzian") else "file"
            fit = [p for p in plans if p.source == loaded or (loaded == "embedded" and p.source == "builtin")]
            plans = fit or plans
            if not fp.tools:
                plans = [p for p in plans if p.tool_mode == "prompted"] or plans
        pinned = self.tool_mode if self.tools_pinned else None
        T.apply(self, plans[0])
        if pinned:
            self.tool_mode = pinned
        if not props:                  # no server to read: keep the generic switches, only the tool protocol is planned
            self.template_kwargs = None

    def _check(self, r) -> None:
        if r.status_code >= 500:
            raise CortexError(f"cortex at {self.url} answered {r.status_code}: {r.text[:200]}", down=True)
        if r.status_code >= 400:
            raise CortexError(f"cortex at {self.url} refused ({r.status_code}): {r.text[:200]}")

    def _stream(self, p: dict, sink) -> tuple[dict, str | None, dict]:
        """The reply as the server streams it: text and thinking go to `sink` as they come; tool calls are gathered.
        Returns what the non-streaming call would: (message, finish_reason, usage)."""
        import httpx
        body = {**p, "stream": True, "stream_options": {"include_usage": True}}
        last = None
        for _ in range(2):
            split = ThinkSplit(sink)
            content, reasoning, calls, finish, usage = [], [], {}, None, {}
            try:
                with self._http.stream("POST", self._path("/v1/chat/completions"), json=body) as r:
                    if r.status_code >= 400:
                        r.read()
                        self._check(r)
                    for ev in _sse(r.iter_lines()):
                        usage = ev.get("usage") or usage
                        for ch in ev.get("choices") or []:
                            d = ch.get("delta") or {}
                            if d.get("reasoning_content"):
                                reasoning.append(d["reasoning_content"])
                                sink("thinking", d["reasoning_content"])
                            if d.get("content"):
                                content.append(d["content"])
                                split.feed(d["content"])
                            for tc in d.get("tool_calls") or []:
                                slot = calls.setdefault(tc.get("index", len(calls)),
                                                        {"id": "", "function": {"name": "", "arguments": ""}})
                                slot["id"] = tc.get("id") or slot["id"]
                                fn = tc.get("function") or {}
                                slot["function"]["name"] += fn.get("name") or ""
                                args = fn.get("arguments")
                                slot["function"]["arguments"] += args if isinstance(args, str) else json.dumps(args) if args else ""
                            finish = ch.get("finish_reason") or finish
                return ({"content": "".join(content), "reasoning_content": "".join(reasoning),
                         "tool_calls": [calls[k] for k in sorted(calls)]}, finish, usage)
            except httpx.TransportError as e:
                if content or reasoning or calls:
                    raise CortexError(f"cortex at {self.url} broke off mid-reply: {e}", down=True) from e
                last = e
        raise CortexError(f"cortex unreachable at {self.url}: {last}", down=True) from last

    def _chat(self, messages, tools, max_tokens, temperature) -> CortexReply:
        """Capability negotiation: a server that refuses tools in the API (no --jinja, a template without tools, a
        provider without function calling) moves this model to emulated tool calls (tools described in the prompt,
        calls read back from the text) and the request is sent again, so every model can use every tool."""
        try:
            return self._chat_once(messages, tools, max_tokens, temperature)
        except CortexError as e:
            if (not tools or e.down or self.tool_mode != "native" or self.tools_pinned
                    or not _NO_TOOLS.search(str(e))):
                raise
            self.tool_mode = "prompted"
            if self.plan is not None:
                from . import templates as T
                key = self.template_key or T.model_key(self.model_id)
                try:
                    T.apply(self, T.BOOK.demote_tools(key, self.plan, f"the server refused native tools: {str(e)[:120]}"))
                except Exception:
                    self.tool_mode = "prompted"
            self.negotiated = f"emulated tool calls (the server refused native ones: {str(e)[:160]})"
            return self._chat_once(messages, tools, max_tokens, temperature)

    def _chat_once(self, messages, tools, max_tokens, temperature) -> CortexReply:
        import httpx
        if self.plan is None and TEMPLATE_AUTO:
            self.auto_plan()
        offered = bool(tools)
        if tools and self.tool_mode == "prompted":
            messages, tools = prompted(messages, tools), None
        p: dict = {"messages": _one_system_first(messages), "max_tokens": max(max_tokens, self.min_reply_tokens),
                   "temperature": temperature}
        if self.model:
            p["model"] = self.model
        if tools:
            p["tools"] = tools
            p["tool_choice"] = "auto"
        if self.seed is not None:
            p["seed"] = self.seed
        if self.local_kwargs:
            p["chat_template_kwargs"] = (dict(self.template_kwargs) if self.template_kwargs is not None
                                         else {"enable_thinking": False, "reasoning_effort": REASONING_EFFORT})
            if self.think:
                p["chat_template_kwargs"]["enable_thinking"] = True
        sink = live_sink()
        if sink is not None:
            msg, finish, u = self._stream(p, sink)
        else:
            last = None
            for _ in range(2):
                try:
                    r = self._http.post(self._path("/v1/chat/completions"), json=p)
                    break
                except httpx.TransportError as e:
                    last = e
            else:
                raise CortexError(f"cortex unreachable at {self.url}: {last}", down=True) from last
            self._check(r)
            data = r.json()
            choice = (data.get("choices") or [{}])[0]
            msg, finish, u = choice.get("message") or {}, choice.get("finish_reason"), data.get("usage") or {}
        calls = []
        for c in msg.get("tool_calls") or []:
            fn = c.get("function") or {}
            args, err = _args(fn.get("arguments"))
            calls.append(ToolCall(str(c.get("id") or "c" + uuid.uuid4().hex[:8]), str(fn.get("name") or ""),
                                  args, err))
        content = msg.get("content") or ""
        self.last_raw = content
        thinking = str(msg.get("reasoning_content") or "").strip() or thoughts_in(content)
        if not calls:
            content, calls = text_tool_calls(content)
        content = clean_reply(content)
        if not content and not calls and msg.get("reasoning_content") and finish == "length":
            content = "(the model spent its whole reply budget thinking; raise HERZIAN_REPLY_CAP or lower its reasoning)"
        if not calls and finish == "length" and "<tool_call>" in (msg.get("content") or ""):
            calls = [ToolCall("c" + uuid.uuid4().hex[:8], _cut_name(msg.get("content") or ""), {}, "arguments are not valid JSON: cut off")]
        if finish == "length":
            cut_off(calls, p["max_tokens"])
        self._adapter.observe(self, offered, calls)
        return CortexReply(content, calls, Usage(int(u.get("prompt_tokens") or 0),
                                                 int(u.get("completion_tokens") or 0), 1), thinking, cut=finish == "length")


def _sse(lines):
    """The JSON events of a server-sent-event stream."""
    for line in lines:
        if not line.startswith("data:"):
            continue
        d = line[5:].strip()
        if d == "[DONE]":
            return
        try:
            yield json.loads(d)
        except ValueError:
            continue


def _to_anthropic(messages: list[dict]) -> tuple[str, list[dict]]:
    system = "\n\n".join(m.get("content") or "" for m in messages if m.get("role") == "system")
    out: list[dict] = []
    for m in messages:
        role = m.get("role")
        if role == "system":
            continue
        if role == "tool":
            block = {"type": "tool_result", "tool_use_id": m.get("tool_call_id"), "content": m.get("content") or ""}
            if out and out[-1]["role"] == "user" and isinstance(out[-1]["content"], list) \
                    and out[-1]["content"] and out[-1]["content"][0].get("type") == "tool_result":
                out[-1]["content"].append(block)
            else:
                out.append({"role": "user", "content": [block]})
            continue
        if role == "assistant" and m.get("tool_calls"):
            blocks = [{"type": "text", "text": m["content"]}] if m.get("content") else []
            for c in m["tool_calls"]:
                fn = c.get("function") or {}
                args, _ = _args(fn.get("arguments"))
                blocks.append({"type": "tool_use", "id": c.get("id"), "name": fn.get("name"), "input": args})
            out.append({"role": "assistant", "content": blocks})
            continue
        c = m.get("content") or ""
        if isinstance(c, list):
            blocks = []
            for part in c:
                if part.get("type") == "image_url":
                    mime, data = _data_url(part["image_url"]["url"])
                    blocks.append({"type": "image", "source": {"type": "base64", "media_type": mime, "data": data}})
                elif part.get("text"):
                    blocks.append({"type": "text", "text": part["text"]})
            c = blocks
        out.append({"role": "assistant" if role == "assistant" else "user", "content": c})
    return system, out


class AnthropicCortex(Cortex):
    """Claude, through the official Anthropic SDK."""
    provider = "anthropic"

    def __init__(self, api_key: str, model: str = ANTHROPIC_MODEL, client=None):
        super().__init__()
        self.model = model
        if client is None:
            import anthropic
            client = anthropic.Anthropic(api_key=api_key)
        self._client = client

    @property
    def model_id(self) -> str:
        return self.model

    def _chat(self, messages, tools, max_tokens, temperature) -> CortexReply:
        import anthropic
        system, msgs = _to_anthropic(messages)
        kw: dict = {"model": self.model, "max_tokens": max_tokens, "messages": msgs}
        if system:
            kw["system"] = system
        if tools:
            kw["tools"] = [{"name": t["function"]["name"], "description": t["function"].get("description", ""),
                            "input_schema": t["function"].get("parameters") or {"type": "object"}}
                           for t in tools]
        sink = live_sink()
        try:
            if sink is not None and hasattr(self._client.messages, "stream"):
                with self._client.messages.stream(**kw) as st:
                    for ev in st:
                        if getattr(ev, "type", "") == "content_block_delta":
                            d = ev.delta
                            if getattr(d, "type", "") == "text_delta":
                                sink("text", d.text)
                            elif getattr(d, "type", "") == "thinking_delta":
                                sink("thinking", d.thinking)
                    r = st.get_final_message()
            else:
                r = self._client.messages.create(**kw)
        except anthropic.APIConnectionError as e:
            raise CortexError(f"Claude unreachable: {e}", down=True) from e
        except anthropic.APIStatusError as e:
            raise CortexError(f"Claude refused ({e.status_code}): {e}", down=e.status_code >= 500) from e
        text, calls = [], []
        for b in r.content:
            if b.type == "text":
                text.append(b.text)
            elif b.type == "tool_use":
                calls.append(ToolCall(b.id, b.name, dict(b.input or {})))
        u = r.usage
        return CortexReply("".join(text), calls, Usage(int(u.input_tokens or 0), int(u.output_tokens or 0), 1))


class GoogleCortex(Cortex):
    """Gemini over its REST API (generateContent with function declarations)."""
    provider = "google"

    def __init__(self, api_key: str, model: str = GOOGLE_MODEL, url: str = GOOGLE_URL,
                 timeout: float = TIMEOUT_S, transport=None):
        super().__init__()
        import httpx
        self.model = model
        self._http = httpx.Client(base_url=url.rstrip("/"), headers={"x-goog-api-key": api_key},
                                  timeout=timeout, transport=transport)

    @property
    def model_id(self) -> str:
        return self.model

    def _chat(self, messages, tools, max_tokens, temperature) -> CortexReply:
        import httpx
        system = "\n\n".join(m.get("content") or "" for m in messages if m.get("role") == "system")
        names = {}
        contents = []
        for m in messages:
            role = m.get("role")
            if role == "system":
                continue
            if role == "tool":
                contents.append({"role": "user", "parts": [{"functionResponse": {
                    "name": names.get(m.get("tool_call_id"), "tool"), "response": {"result": m.get("content")}}}]})
            elif role == "assistant":
                parts = [{"text": m["content"]}] if m.get("content") else []
                for c in m.get("tool_calls") or []:
                    fn = c.get("function") or {}
                    names[c.get("id")] = fn.get("name")
                    parts.append({"functionCall": {"name": fn.get("name"), "args": _args(fn.get("arguments"))[0]}})
                contents.append({"role": "model", "parts": parts or [{"text": ""}]})
            else:
                c = m.get("content") or ""
                if isinstance(c, list):
                    parts = []
                    for part in c:
                        if part.get("type") == "image_url":
                            mime, data = _data_url(part["image_url"]["url"])
                            parts.append({"inline_data": {"mime_type": mime, "data": data}})
                        elif part.get("text"):
                            parts.append({"text": part["text"]})
                    contents.append({"role": "user", "parts": parts or [{"text": ""}]})
                else:
                    contents.append({"role": "user", "parts": [{"text": c}]})
        body: dict = {"contents": contents,
                      "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            body["tools"] = [{"functionDeclarations": [
                {"name": t["function"]["name"], "description": t["function"].get("description", ""),
                 "parameters": t["function"].get("parameters") or {"type": "object", "properties": {}}}
                for t in tools]}]
        if self.think:
            body["generationConfig"]["thinkingConfig"] = {"includeThoughts": True}
        sink = live_sink()
        text, thought, calls, u = [], [], [], {}

        def take(data: dict) -> None:
            nonlocal u
            u = data.get("usageMetadata") or u
            for p in ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []:
                if "text" in p:
                    (thought if p.get("thought") else text).append(p["text"])
                    if sink is not None:
                        sink("thinking" if p.get("thought") else "text", p["text"])
                if "functionCall" in p:
                    fc = p["functionCall"]
                    calls.append(ToolCall("g" + uuid.uuid4().hex[:8], fc.get("name", ""), dict(fc.get("args") or {})))

        try:
            if sink is not None:
                with self._http.stream("POST", f"/models/{self.model}:streamGenerateContent", params={"alt": "sse"},
                                       json=body) as r:
                    if r.status_code >= 400:
                        r.read()
                        raise CortexError(f"Gemini refused ({r.status_code}): {r.text[:200]}", down=r.status_code >= 500)
                    for ev in _sse(r.iter_lines()):
                        take(ev)
            else:
                r = self._http.post(f"/models/{self.model}:generateContent", json=body)
                if r.status_code >= 400:
                    raise CortexError(f"Gemini refused ({r.status_code}): {r.text[:200]}", down=r.status_code >= 500)
                take(r.json())
        except httpx.TransportError as e:
            raise CortexError(f"Gemini unreachable: {e}", down=True) from e
        return CortexReply("".join(text), calls, Usage(int(u.get("promptTokenCount") or 0),
                                                       int(u.get("candidatesTokenCount") or 0), 1), "".join(thought).strip())


def make_cortex(provider: str, model: str | None = None, api_key: str = "", url: str | None = None) -> Cortex:
    """The cortex for a provider id (a PRESETS key, 'anthropic', 'google' or 'custom')."""
    if provider == "anthropic":
        return AnthropicCortex(api_key, model or ANTHROPIC_MODEL)
    if provider == "google":
        return GoogleCortex(api_key, model or GOOGLE_MODEL)
    if provider == "custom":
        if not url:
            raise ValueError("a custom cortex needs a URL")
        return OpenAICortex(url, api_key, model)
    preset = PRESETS.get(provider)
    if preset is None:
        raise ValueError(f"unknown provider {provider}")
    if provider == "llama-server":
        return OpenAICortex(url or preset["url"], api_key or API_KEY, model)
    return OpenAICortex(url or preset["url"], api_key, model, local_kwargs=False)
