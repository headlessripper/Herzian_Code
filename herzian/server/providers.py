"""Every place a cortex can come from, with what the person needs to set it up.

- local: a server on this PC (llama-server through Models, Ollama, LM Studio, vLLM). `setup` says how to start it.
- frontier: the labs' own APIs (Claude, Gemini, GPT, Grok, DeepSeek, Mistral, Kimi, Qwen). A key, then a model.
- remote: hosts and routers serving many models (OpenRouter, Groq, Together, ...). A key, then a model.

`models(provider)` asks the provider which models it has (with the person's key), so the cortex picker lists real ids
instead of making the person type them."""
from __future__ import annotations

from Core.config import setting

MODELS_TIMEOUT_S = setting("ALPHA_AC_MODELS_TIMEOUT_S", 15.0, "Seconds a provider's model list may take.")
MODELS_MAX = setting("ALPHA_AC_MODELS_MAX", 400, "Models listed per provider at most.")

INFO: dict[str, dict] = {
    # ---- local ----------------------------------------------------------------------------------
    "llama-server": {"where": "local", "setup": [
        "Open Models (the box icon) and pick a GGUF you downloaded, or get one from Discover.",
        "Press Load. Herzian Code starts its own llama-server for it; this row turns ready when it answers."],
        "action": "models"},
    "ollama": {"where": "local", "keyUrl": "https://ollama.com/download", "setup": [
        "Install Ollama from ollama.com/download.",
        "In a terminal: ollama pull qwen3:8b   (or any model from ollama.com/library)",
        "Ollama runs in the background after install (or: ollama serve)."]},
    "lmstudio": {"where": "local", "keyUrl": "https://lmstudio.ai", "setup": [
        "Install LM Studio from lmstudio.ai and download a model in it.",
        "Developer tab > Start Server (port 1234), and load the model."]},
    "vllm": {"where": "local", "setup": [
        "On Linux/WSL with an NVIDIA GPU: pip install vllm",
        "vllm serve Qwen/Qwen3-8B --port 8000 --enable-auto-tool-choice --tool-call-parser hermes"]},
    "opencode": {"where": "local", "setup": ["Start OpenCode's OpenAI-compatible server on port 4096."]},
    # ---- frontier labs --------------------------------------------------------------------------
    "anthropic": {"where": "frontier", "label": "Anthropic (Claude)", "keyUrl": "https://console.anthropic.com/settings/keys",
                  "keyHint": "sk-ant-…", "default": "claude-opus-5-5",
                  "suggest": ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5", "claude-fable-5-2"],
                  "setup": ["console.anthropic.com: sign in, add credits under Billing.",
                            "Settings > API Keys > Create Key, copy it (starts sk-ant-), paste it here."]},
    "google": {"where": "frontier", "label": "Google (Gemini)", "keyUrl": "https://aistudio.google.com/apikey",
               "keyHint": "AIza…", "default": "gemini-2.5-pro",
               "suggest": ["gemini-2.5-pro", "gemini-2.5-flash"],
               "setup": ["aistudio.google.com/apikey: Create API key, paste it here (free tier available)."]},
    "openai": {"where": "frontier", "label": "OpenAI (GPT)", "keyUrl": "https://platform.openai.com/api-keys",
               "keyHint": "sk-…", "default": "gpt-5", "suggest": ["gpt-5", "gpt-5-mini", "gpt-4.1", "o3"],
               "setup": ["platform.openai.com: add credits under Billing.", "API keys > Create new secret key, paste it here."]},
    "xai": {"where": "frontier", "label": "xAI (Grok)", "keyUrl": "https://console.x.ai", "keyHint": "xai-…",
            "default": "grok-4", "suggest": ["grok-4", "grok-code-fast-1"],
            "setup": ["console.x.ai: create an API key, paste it here."]},
    "deepseek": {"where": "frontier", "label": "DeepSeek", "keyUrl": "https://platform.deepseek.com/api_keys",
                 "keyHint": "sk-…", "default": "deepseek-chat", "suggest": ["deepseek-chat", "deepseek-reasoner"],
                 "setup": ["platform.deepseek.com: top up, then API keys > Create, paste it here."]},
    "mistral": {"where": "frontier", "label": "Mistral", "keyUrl": "https://console.mistral.ai/api-keys",
                "default": "mistral-large-latest", "suggest": ["mistral-large-latest", "codestral-latest", "devstral-medium-latest"],
                "setup": ["console.mistral.ai: API Keys > Create new key, paste it here."]},
    "moonshot": {"where": "frontier", "label": "Moonshot (Kimi)", "keyUrl": "https://platform.moonshot.ai/console/api-keys",
                 "default": "kimi-k2-0905-preview", "setup": ["platform.moonshot.ai: create an API key, paste it here."]},
    "qwen": {"where": "frontier", "label": "Qwen (DashScope)", "keyUrl": "https://bailian.console.alibabacloud.com/?apiKey=1",
             "default": "qwen3-coder-plus", "setup": ["Alibaba Cloud Model Studio: create an API key, paste it here."]},
    # ---- hosts and routers ----------------------------------------------------------------------
    "openrouter": {"where": "remote", "keyUrl": "https://openrouter.ai/settings/keys", "keyHint": "sk-or-…",
                   "default": "anthropic/claude-sonnet-5-5",
                   "setup": ["openrouter.ai: sign in and buy credits.", "Keys > Create key (starts sk-or-), paste it here.",
                             "Pick any of its models below (one key reaches Claude, GPT, Gemini, Llama, Qwen…)."]},
    "groq": {"where": "remote", "keyUrl": "https://console.groq.com/keys", "keyHint": "gsk_…", "default": "openai/gpt-oss-120b",
             "setup": ["console.groq.com/keys: Create API Key, paste it here."]},
    "together": {"where": "remote", "keyUrl": "https://api.together.ai/settings/api-keys", "setup": ["api.together.ai: create a key, paste it here."]},
    "fireworks": {"where": "remote", "keyUrl": "https://fireworks.ai/account/api-keys", "setup": ["fireworks.ai: create a key, paste it here."]},
    "cerebras": {"where": "remote", "keyUrl": "https://cloud.cerebras.ai", "setup": ["cloud.cerebras.ai: API Keys, paste one here."]},
    "deepinfra": {"where": "remote", "keyUrl": "https://deepinfra.com/dash/api_keys", "setup": ["deepinfra.com: create a key, paste it here."]},
    "nvidia": {"where": "remote", "keyUrl": "https://build.nvidia.com", "keyHint": "nvapi-…", "setup": ["build.nvidia.com: Get API Key, paste it here."]},
    "huggingface": {"where": "remote", "keyUrl": "https://huggingface.co/settings/tokens", "keyHint": "hf_…",
                    "setup": ["huggingface.co/settings/tokens: a token with 'Make calls to Inference Providers', paste it here."]},
    "sambanova": {"where": "remote", "keyUrl": "https://cloud.sambanova.ai/apis", "setup": ["cloud.sambanova.ai: create a key, paste it here."]},
    "perplexity": {"where": "remote", "keyUrl": "https://www.perplexity.ai/settings/api", "default": "sonar-pro", "setup": ["perplexity.ai/settings/api: generate a key, paste it here."]},
    "azure": {"where": "remote", "setup": ["Your Azure OpenAI resource: set its endpoint URL and key here.",
                                           "Endpoint looks like https://NAME.openai.azure.com/openai/deployments/DEPLOYMENT"]},
}

FRONTIER = [p for p, v in INFO.items() if v["where"] == "frontier"]


def info(provider: str) -> dict:
    return INFO.get(provider, {"where": "remote", "setup": []})


def models(provider: str, key: str, url: str) -> list[dict]:
    """The models a provider offers, asked of the provider itself."""
    import httpx
    out: list[dict] = []
    with httpx.Client(timeout=MODELS_TIMEOUT_S, follow_redirects=True) as h:
        if provider == "anthropic":
            r = h.get("https://api.anthropic.com/v1/models?limit=100",
                      headers={"x-api-key": key, "anthropic-version": "2023-06-01"})
            r.raise_for_status()
            out = [{"id": m["id"], "label": m.get("display_name") or m["id"], "contextK": 200} for m in r.json().get("data", [])]
        elif provider == "google":
            r = h.get(f"{url.rstrip('/')}/models", params={"key": key, "pageSize": 200})
            r.raise_for_status()
            for m in r.json().get("models", []):
                if "generateContent" in (m.get("supportedGenerationMethods") or []):
                    mid = m["name"].split("/", 1)[-1]
                    out.append({"id": mid, "label": m.get("displayName") or mid,
                                "contextK": int((m.get("inputTokenLimit") or 0) / 1000) or None})
        else:
            r = h.get(f"{url.rstrip('/')}/models", headers={"Authorization": f"Bearer {key}"} if key else {})
            r.raise_for_status()
            data = r.json()
            rows = data.get("data", data if isinstance(data, list) else [])
            for m in rows:
                mid = m.get("id") or m.get("name")
                if not mid:
                    continue
                row = {"id": mid, "label": m.get("name") or mid}
                if m.get("context_length"):
                    row["contextK"] = int(m["context_length"] / 1000)
                p = m.get("pricing") or {}
                try:
                    if p.get("prompt") is not None:
                        row["costPerMTok"] = round(float(p["prompt"]) * 1e6, 2)
                except (TypeError, ValueError):
                    pass
                if m.get("supported_parameters") is not None:
                    row["tools"] = "tools" in m["supported_parameters"]
                out.append(row)
    out.sort(key=lambda m: m["id"])
    return out[:int(MODELS_MAX)]
