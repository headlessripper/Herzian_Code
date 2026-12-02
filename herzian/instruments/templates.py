"""Chat templates, chosen per model and checked, not assumed.

A local model only behaves if its prompt is laid out the way it was trained (its chat template), its tools are
offered the way that template understands, and its thinking is switched the way that family switches it. Herzian
works this out for every model it runs or connects to:

1. Read what the model says about itself: the GGUF header (architecture, name, embedded `tokenizer.chat_template`)
   or, for a running llama-server, `/props` (the template it loaded and its capabilities).
2. Fingerprint the template: which family it belongs to (ChatML/Qwen, Llama 3, Mistral, Gemma, gpt-oss harmony,
   DeepSeek, Phi, GLM, Granite, LFM), whether it renders tool definitions, whether it has a thinking switch.
3. Plan: keep the embedded template when it is sound; otherwise use llama.cpp's built-in template for the family,
   or Herzian's bundled ChatML-with-tools template. Tools go native when the template renders them, prompted (in
   the text, parsed back from <tool_call> blocks) when it does not. Thinking is turned off the family's own way.
4. Check: a two-call probe after the model loads (a plain reply must not leak another family's control tokens;
   one tool call must come back valid). A plan that fails is replaced by the next candidate.
5. Remember: the plan that passed is stored per model file, so the next start goes straight to it, and a model
   whose native tool calls keep failing in real sessions is moved to prompted tools.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from dataclasses import asdict, dataclass, field

from Core.config import setting

PROBE_MAX_TOKENS = setting("HERZIAN_TEMPLATE_PROBE_TOKENS", 384, "Reply token budget of each template probe call.")
TEMPLATE_MAX_CHARS = setting("HERZIAN_TEMPLATE_MAX_CHARS", 200000, "Longest embedded chat template read from a GGUF header.")
ADAPT_WINDOW = setting("HERZIAN_TEMPLATE_ADAPT_WINDOW", 10, "Recent tool-offering replies judged when deciding to move a model to prompted tools.")
ADAPT_BAD = setting("HERZIAN_TEMPLATE_ADAPT_BAD", 3, "Malformed native tool calls within that window that move a model to prompted tools.")

BUNDLED_DIR = os.path.join(os.path.dirname(__file__), "chat_templates")
CHATML_TOOLS = os.path.join(BUNDLED_DIR, "chatml-tools.jinja")


@dataclass(frozen=True)
class Family:
    name: str
    markers: tuple[str, ...]            # any of these in the template text identifies the family
    names: tuple[str, ...]              # fragments of the architecture / model name
    builtin: str                        # llama.cpp's built-in template name ("" = none fits)
    reasoning: str = "none"             # llama-server --reasoning-format
    think_off: dict = field(default_factory=dict)   # chat_template_kwargs that keep thinking out of replies
    leak: tuple[str, ...] = ()          # this family's control tokens: seen in a reply, the template is wrong
    chatml: bool = False                # the bundled ChatML-with-tools template fits it


# Order matters: the first family whose markers appear wins (gpt-oss before ChatML, Qwen3 before plain ChatML).
FAMILIES: tuple[Family, ...] = (
    Family("gpt-oss", ("<|channel|>", "<|start|>assistant"), ("gpt-oss", "gptoss"), "", "auto",
           {"reasoning_effort": "low"}, ("<|channel|>", "<|start|>")),
    Family("qwen3", ("enable_thinking",), ("qwen3", "qwen3moe", "qwen35", "qwen3next"), "chatml", "deepseek",
           {"enable_thinking": False}, ("<|im_start|>", "<|im_end|>"), True),
    Family("lfm", ("List of tools: [", "<|tool_call_start|>", "keep_past_thinking"), ("lfm2", "lfm"), "chatml", "none", {},
           ("<|im_start|>", "<|im_end|>"), True),
    Family("deepseek-r1", ("<｜Assistant｜>",), ("deepseek-r1", "deepseek2"), "deepseek3", "deepseek", {},
           ("<｜Assistant｜>", "<｜User｜>", "<｜end▁of▁sentence｜>")),
    Family("llama3", ("<|start_header_id|>",), ("llama", "llama3"), "llama3", "none", {},
           ("<|start_header_id|>", "<|eot_id|>")),
    Family("mistral", ("[INST]", "[AVAILABLE_TOOLS]"), ("mistral", "mistral3", "ministral", "devstral", "codestral"),
           "mistral-v7", "none", {}, ("[INST]", "[/INST]")),
    Family("gemma", ("<start_of_turn>",), ("gemma", "gemma2", "gemma3", "gemma3n"), "gemma", "none", {},
           ("<start_of_turn>", "<end_of_turn>")),
    Family("glm", ("[gMASK]",), ("glm", "chatglm", "glm4"), "chatglm4", "none", {},
           ("[gMASK]", "<|user|>")),
    Family("phi", ("<|im_sep|>", "<|end|>"), ("phi3", "phi4", "phi"), "phi4", "none", {},
           ("<|im_sep|>", "<|end|>")),
    Family("granite", ("<|start_of_role|>",), ("granite",), "granite", "none", {},
           ("<|start_of_role|>", "<|end_of_role|>")),
    Family("chatml", ("<|im_start|>",), ("qwen2", "qwen", "smollm", "hermes", "olmo"), "chatml", "none", {},
           ("<|im_start|>", "<|im_end|>"), True),
)
UNKNOWN = Family("unknown", (), (), "chatml", "none", {}, ("<|im_start|>",), True)
BY_NAME = {f.name: f for f in FAMILIES}
# Control tokens of every family: a reply that contains any of them was rendered with the wrong template.
ALL_LEAKS = tuple(sorted({t for f in FAMILIES for t in f.leak}, key=len, reverse=True))


@dataclass
class Fingerprint:
    family: str
    tools: bool          # the template renders tool definitions
    thinking: bool       # the template has a thinking switch or opens <think>
    system: bool         # the template places a system message
    has_template: bool
    source: str          # "template" (identified from the text) or "name" (from architecture / file name)


def fingerprint(template: str | None, arch: str = "", name: str = "") -> Fingerprint:
    t = template or ""
    fam = next((f for f in FAMILIES if any(m in t for m in f.markers)), None) if t else None
    source = "template"
    if fam is None:
        hay = f"{arch} {name}".lower()
        fam = next((f for f in FAMILIES if any(n in hay for n in f.names)), UNKNOWN)
        source = "name"
    tools = bool(t) and bool(re.search(r"\btools\b", t)) and bool(re.search(r"tool_call|tool call|function|AVAILABLE_TOOLS|List of tools", t))
    thinking = bool(t) and ("enable_thinking" in t or "<think>" in t or "reasoning_effort" in t or "<|channel|>" in t)
    system = bool(t) and "system" in t
    return Fingerprint(fam.name, tools, thinking, system, bool(t), source)


@dataclass
class TemplatePlan:
    family: str
    source: str            # embedded | builtin | file
    template: str          # built-in name or .jinja path ("" for embedded)
    tool_mode: str         # native | prompted
    reasoning: str         # llama-server --reasoning-format
    kwargs: dict           # chat_template_kwargs sent with every request
    reason: str

    def key(self) -> str:
        return f"{self.source}:{self.template or '-'}:{self.tool_mode}"

    def server_args(self) -> list[str]:
        """llama-server flags that load this plan's template."""
        if self.source == "builtin":          # llama.cpp's own (non-jinja) template for the family
            out = ["--chat-template", self.template]
        elif self.source == "file":
            out = ["--jinja", "--chat-template-file", self.template]
        else:
            out = ["--jinja"]
        if self.reasoning and self.reasoning != "auto":
            out += ["--reasoning-format", self.reasoning]
        return out

    def to_dict(self) -> dict:
        return asdict(self)

    @staticmethod
    def from_dict(d: dict) -> "TemplatePlan":
        return TemplatePlan(**{k: d[k] for k in ("family", "source", "template", "tool_mode", "reasoning", "kwargs", "reason")})


def candidates(fp: Fingerprint, reasoning_effort: str = "low") -> list[TemplatePlan]:
    """Plans to try, best first."""
    fam = BY_NAME.get(fp.family, UNKNOWN)
    kwargs = dict(fam.think_off)
    if "reasoning_effort" in kwargs:
        kwargs["reasoning_effort"] = reasoning_effort
    out: list[TemplatePlan] = []
    if fp.has_template:
        if fp.tools:
            out.append(TemplatePlan(fam.name, "embedded", "", "native", fam.reasoning, kwargs,
                                    "the model's own template renders tools"))
        elif fam.chatml and os.path.isfile(CHATML_TOOLS):
            out.append(TemplatePlan(fam.name, "file", CHATML_TOOLS, "native", fam.reasoning, kwargs,
                                    "the model's own template drops tools; Herzian's ChatML-with-tools template adds them"))
        out.append(TemplatePlan(fam.name, "embedded", "", "prompted", fam.reasoning, kwargs,
                                "the model's own template, tools written into the prompt"))
    elif fp.tools:      # an endpoint that applies its own template (hosted, Ollama, LM Studio): native first
        out.append(TemplatePlan(fam.name, "embedded", "", "native", fam.reasoning, kwargs,
                                "the server applies the model's template; native tools until proven otherwise"))
        out.append(TemplatePlan(fam.name, "embedded", "", "prompted", fam.reasoning, kwargs,
                                "the server applies the model's template, tools written into the prompt"))
    if fam.builtin:
        out.append(TemplatePlan(fam.name, "builtin", fam.builtin, "prompted", fam.reasoning, {},
                                f"llama.cpp's built-in {fam.builtin} template" +
                                ("" if fp.has_template else " (the model file carries no template)")))
    if fam.chatml and os.path.isfile(CHATML_TOOLS) and not any(p.source == "file" for p in out):
        out.append(TemplatePlan(fam.name, "file", CHATML_TOOLS, "native", fam.reasoning, kwargs,
                                "Herzian's ChatML-with-tools template"))
    if not out:
        out.append(TemplatePlan(fam.name, "builtin", "chatml", "prompted", "none", {}, "last resort: plain ChatML"))
    return out


# ---- what the model says about itself ---------------------------------------------------------------------------
def from_gguf(path: str) -> tuple[Fingerprint, dict]:
    from . import gguf
    meta = gguf.read(path, keep=("tokenizer.chat_template",))
    tmpl = meta.get("tokenizer.chat_template") or ""
    name = meta.get("general.name") or meta.get("general.basename") or os.path.basename(path)
    return fingerprint(tmpl, meta.get("general.architecture", ""), f"{name} {os.path.basename(path)}"), meta


def from_props(props: dict, model_id: str = "") -> Fingerprint:
    """A running llama-server: the template it loaded (/props) and the model it serves."""
    tmpl = props.get("chat_template") or ""
    path = props.get("model_path") or ""
    fp = fingerprint(tmpl, "", f"{model_id} {os.path.basename(path)}")
    caps = props.get("chat_template_caps") or {}
    if "supports_tools" in caps or "supports_tool_calls" in caps:
        fp.tools = bool(caps.get("supports_tool_calls", caps.get("supports_tools")))
    return fp


def from_name(model_id: str) -> Fingerprint:
    """A hosted or opaque endpoint (Ollama, LM Studio, vLLM): only the name to go on; the server owns the template."""
    fp = fingerprint("", "", model_id)
    fp.tools = True          # these servers apply the template themselves; native tools until proven otherwise
    return fp


# ---- the probe ----------------------------------------------------------------------------------------------------
def leaked(text: str) -> str:
    """The first control token in a reply (a sign the template is wrong), or ''."""
    for tok in ALL_LEAKS:
        if tok in (text or ""):
            return tok
    return ""


PROBE_TOOL = {"type": "function", "function": {
    "name": "read_file", "description": "Read a text file in the project.",
    "parameters": {"type": "object", "properties": {"path": {"type": "string", "description": "file path"}},
                   "required": ["path"]}}}


def probe(cortex, plan: TemplatePlan) -> dict:
    """Two small calls with the plan applied: a plain reply, then one tool call."""
    from .cortex import CortexError
    apply(cortex, plan)
    out = {"plan": plan.key(), "at": time.time()}
    try:
        r = cortex.chat([{"role": "system", "content": "Answer in one short line."},
                         {"role": "user", "content": "Reply with the single word: ready"}], max_tokens=int(PROBE_MAX_TOKENS))
        raw = getattr(cortex, "last_raw", "") or r.content
        out["leak"] = leaked(raw)
        out["chat"] = bool(r.content.strip()) and not out["leak"]
        r = cortex.chat([{"role": "system", "content": "You operate a coding harness. Answer by calling exactly one tool."},
                         {"role": "user", "content": "Show me what is in src/app.py."}], [PROBE_TOOL],
                        max_tokens=int(PROBE_MAX_TOKENS))
        call = r.tool_calls[0] if r.tool_calls else None
        out["tool"] = bool(call and call.name == "read_file" and not call.error and "path" in (call.arguments or {}))
        out["leak"] = out["leak"] or leaked(getattr(cortex, "last_raw", "") or r.content)
    except CortexError as e:            # the server did not answer: no verdict on the template
        out.update(chat=None, tool=None, error=str(e)[:200], ok=None)
        return out
    out["ok"] = bool(out.get("chat") and out.get("tool") and not out.get("leak"))
    return out


def apply(cortex, plan: TemplatePlan) -> None:
    """Point a cortex at a plan: how it sends tools and what template switches it sets."""
    if hasattr(cortex, "tool_mode"):
        cortex.tool_mode = plan.tool_mode
    if hasattr(cortex, "template_kwargs"):
        cortex.template_kwargs = dict(plan.kwargs)
    cortex.plan = plan


# ---- memory: the plan that worked, per model ------------------------------------------------------------------------
def model_key(path_or_id: str) -> str:
    """A model file by name and size (the same file anywhere on disk); an endpoint model by its id."""
    try:
        return f"{os.path.basename(path_or_id).lower()}:{os.path.getsize(path_or_id)}"
    except OSError:
        return (path_or_id or "?").lower()


class TemplateBook:
    """Plans that passed (or failed) the probe and real sessions, per model."""

    def __init__(self, path: str | None):
        self.path = path
        self._lock = threading.Lock()
        self.data: dict = {}
        if path and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    self.data = json.load(f)
            except (OSError, ValueError):
                self.data = {}

    def _save(self) -> None:
        if not self.path:
            return
        tmp = self.path + ".tmp"
        with open(tmp, "w", encoding="utf-8", newline="\n") as f:
            json.dump(self.data, f, indent=1)
        os.replace(tmp, self.path)

    def entry(self, key: str) -> dict:
        return self.data.get(key) or {}

    def known_good(self, key: str) -> TemplatePlan | None:
        g = self.entry(key).get("good")
        return TemplatePlan.from_dict(g) if g else None

    def failed(self, key: str) -> set[str]:
        return set(self.entry(key).get("failed", []))

    def record(self, key: str, plan: TemplatePlan, result: dict) -> None:
        if result.get("ok") is None:     # inconclusive (the server did not answer)
            return
        with self._lock:
            e = self.data.setdefault(key, {"failed": [], "probes": []})
            e["probes"] = (e.get("probes", []) + [{**result, "plan": plan.key()}])[-10:]
            if result.get("ok"):
                e["good"] = plan.to_dict()
                e["failed"] = [k for k in e.get("failed", []) if k != plan.key()]
            elif plan.key() not in e.get("failed", []):
                e["failed"] = e.get("failed", []) + [plan.key()]
                if (e.get("good") or {}) and TemplatePlan.from_dict(e["good"]).key() == plan.key():
                    e.pop("good", None)
            self._save()

    def demote_tools(self, key: str, plan: TemplatePlan, why: str) -> TemplatePlan:
        """Real sessions showed native tool calls failing: the same template, tools in the prompt from now on."""
        new = TemplatePlan(plan.family, plan.source, plan.template, "prompted", plan.reasoning, plan.kwargs,
                           f"moved to prompted tools: {why}")
        with self._lock:
            e = self.data.setdefault(key, {"failed": [], "probes": []})
            e["good"] = new.to_dict()
            e["failed"] = sorted(set(e.get("failed", [])) | {plan.key()})
            e["demoted"] = {"from": plan.key(), "why": why, "at": time.time()}
            self._save()
        return new

    def choose(self, key: str, fp: Fingerprint, reasoning_effort: str = "low") -> list[TemplatePlan]:
        """Candidates in order: the plan that worked before first, plans that failed before last."""
        good = self.known_good(key)
        bad = self.failed(key)
        rest = [p for p in candidates(fp, reasoning_effort) if not good or p.key() != good.key()]
        rest.sort(key=lambda p: p.key() in bad)
        return ([good] if good else []) + rest


BOOK = TemplateBook(None)          # the backend points this at its own file when it starts


def use_book(path: str) -> TemplateBook:
    global BOOK
    BOOK = TemplateBook(path)
    return BOOK


class Adapter:
    """Watches a cortex's real tool calls; native calls that keep coming back malformed move the model to
    prompted tools (and the book remembers it)."""

    def __init__(self):
        self.recent: list[bool] = []

    def observe(self, cortex, offered_tools: bool, calls: list) -> None:
        plan = getattr(cortex, "plan", None)
        if (not offered_tools or plan is None or getattr(cortex, "tool_mode", "") != "native"
                or getattr(cortex, "tools_pinned", False)):
            return
        bad = any(getattr(c, "error", None) and "cut off" not in str(c.error) and "token limit" not in str(c.error)
                  for c in calls)
        self.recent = (self.recent + [bad])[-int(ADAPT_WINDOW):]
        if sum(self.recent) >= int(ADAPT_BAD):
            key = getattr(cortex, "template_key", "") or model_key(getattr(cortex, "model_id", ""))
            new = BOOK.demote_tools(key, plan, f"{sum(self.recent)} malformed native tool calls in the last {len(self.recent)} replies")
            apply(cortex, new)
            self.recent = []
