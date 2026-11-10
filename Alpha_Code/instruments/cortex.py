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

import json
import logging
import re
import uuid
from dataclasses import dataclass, field

from Core.config import setting
from Language_Drive.LLMRunner.remote import API_KEY, TIMEOUT_S, URL, _one_system_first

MAX_TOKENS = setting("ALPHA_AC_MAX_TOKENS", 512, "Reply token budget per cortex call in Alpha Code.")
TEMPERATURE = setting("ALPHA_AC_TEMPERATURE", 0.2, "Sampling temperature for Alpha Code's cortex calls.")
TOOL_MODE = setting("ALPHA_AC_TOOL_MODE", "native",
                    "How the OpenAI-compatible cortex gets tools: native (in the API) or prompted (in the text).")
MIN_REPLY_TOKENS = setting("ALPHA_AC_MIN_REPLY_TOKENS", 0,
                           "Floor on the reply token budget, for reasoning models that think before they answer.")
ANTHROPIC_MODEL = setting("ALPHA_AC_ANTHROPIC_MODEL", "claude-opus-5-5",
                          "Default Claude model when the person connects an Anthropic key.")
GOOGLE_MODEL = setting("ALPHA_AC_GOOGLE_MODEL", "gemini-2.5-pro",
                       "Default Gemini model when the person connects a Google key.")
GOOGLE_URL = setting("ALPHA_AC_GOOGLE_URL", "https://generativelanguage.googleapis.com/v1beta",
                     "Base URL of the Gemini REST API.")

log = logging.getLogger("alpha.code.cortex")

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


class CortexError(RuntimeError):
    """The cortex could not answer. `down` is True when it is unreachable (retry later),
    False when it refused the request."""

    def __init__(self, message: str, down: bool = False):
        super().__init__(message)
        self.down = down


_TEXT_CALL = re.compile(r"<tool_call>\s*(\{.*?\})\s*</tool_call>", re.DOTALL)


def _args(raw) -> tuple[dict, str | None]:
    if isinstance(raw, dict):
        return raw, None
    try:
        v = json.loads(raw or "{}")
        return (v, None) if isinstance(v, dict) else ({}, "arguments are not an object")
    except (TypeError, ValueError) as e:
        return {}, f"arguments are not valid JSON: {e}"


def text_tool_calls(content: str) -> tuple[str, list[ToolCall]]:
    """Recover tool calls a model wrote as text (<tool_call>{...}</tool_call>)."""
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


class Cortex:
    """A connected model. Subclasses implement `_chat`."""
    provider = "base"

    def __init__(self):
        self.seed: int | None = None

    @property
    def model_id(self) -> str:
        return "unknown"

    def health(self) -> bool:
        return True

    def chat(self, messages: list[dict], tools: list[dict] | None = None,
             max_tokens: int = MAX_TOKENS, temperature: float = TEMPERATURE) -> CortexReply:
        return self._chat(messages, tools, max_tokens, temperature)

    def _chat(self, messages, tools, max_tokens, temperature) -> CortexReply:
        raise NotImplementedError


def _merge_roles(messages: list[dict]) -> list[dict]:
    out: list[dict] = []
    for m in messages:
        if out and out[-1]["role"] == m["role"] and m["role"] != "system":
            out[-1] = {"role": m["role"], "content": (out[-1]["content"] or "") + "\n\n" + (m["content"] or "")}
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
            out.append({"role": "user", "content": "Tool result:\n" + content})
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
        if tool_mode not in ("native", "prompted"):
            raise ValueError(f"unknown tool mode {tool_mode}")
        self.tool_mode = tool_mode
        self.min_reply_tokens = int(min_reply_tokens)    # reasoning models think before they answer
        self.url = url.rstrip("/")
        self.model = model
        self._model_id = model
        # llama-server takes chat_template_kwargs (thinking off); hosted APIs may reject unknown keys.
        self.local_kwargs = (("127.0.0.1" in self.url or "localhost" in self.url or ":8080" in self.url)
                             if local_kwargs is None else local_kwargs)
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

    def _chat(self, messages, tools, max_tokens, temperature) -> CortexReply:
        import httpx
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
            p["chat_template_kwargs"] = {"enable_thinking": False}
        last = None
        for _ in range(2):
            try:
                r = self._http.post(self._path("/v1/chat/completions"), json=p)
                break
            except httpx.TransportError as e:
                last = e
        else:
            raise CortexError(f"cortex unreachable at {self.url}: {last}", down=True) from last
        if r.status_code >= 500:
            raise CortexError(f"cortex at {self.url} answered {r.status_code}: {r.text[:200]}", down=True)
        if r.status_code >= 400:
            raise CortexError(f"cortex at {self.url} refused ({r.status_code}): {r.text[:200]}")
        data = r.json()
        msg = (data.get("choices") or [{}])[0].get("message") or {}
        calls = []
        for c in msg.get("tool_calls") or []:
            fn = c.get("function") or {}
            args, err = _args(fn.get("arguments"))
            calls.append(ToolCall(str(c.get("id") or "c" + uuid.uuid4().hex[:8]), str(fn.get("name") or ""),
                                  args, err))
        content = msg.get("content") or ""
        if not calls:
            content, calls = text_tool_calls(content)
        u = data.get("usage") or {}
        return CortexReply(content, calls, Usage(int(u.get("prompt_tokens") or 0),
                                                 int(u.get("completion_tokens") or 0), 1))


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
        out.append({"role": "assistant" if role == "assistant" else "user", "content": m.get("content") or ""})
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
        try:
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
                contents.append({"role": "user", "parts": [{"text": m.get("content") or ""}]})
        body: dict = {"contents": contents,
                      "generationConfig": {"maxOutputTokens": max_tokens, "temperature": temperature}}
        if system:
            body["systemInstruction"] = {"parts": [{"text": system}]}
        if tools:
            body["tools"] = [{"functionDeclarations": [
                {"name": t["function"]["name"], "description": t["function"].get("description", ""),
                 "parameters": t["function"].get("parameters") or {"type": "object", "properties": {}}}
                for t in tools]}]
        try:
            r = self._http.post(f"/models/{self.model}:generateContent", json=body)
        except httpx.TransportError as e:
            raise CortexError(f"Gemini unreachable: {e}", down=True) from e
        if r.status_code >= 400:
            raise CortexError(f"Gemini refused ({r.status_code}): {r.text[:200]}", down=r.status_code >= 500)
        data = r.json()
        parts = ((data.get("candidates") or [{}])[0].get("content") or {}).get("parts") or []
        text, calls = [], []
        for p in parts:
            if "text" in p:
                text.append(p["text"])
            if "functionCall" in p:
                fc = p["functionCall"]
                calls.append(ToolCall("g" + uuid.uuid4().hex[:8], fc.get("name", ""), dict(fc.get("args") or {})))
        u = data.get("usageMetadata") or {}
        return CortexReply("".join(text), calls, Usage(int(u.get("promptTokenCount") or 0),
                                                       int(u.get("candidatesTokenCount") or 0), 1))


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
