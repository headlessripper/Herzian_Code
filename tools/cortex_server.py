"""Serve Alpha's cortex from this machine: llama.cpp's llama-server with an
OpenAI-compatible API, so Alpha can run on another laptop and think with this
one's GPU (ALPHA_LLM_BACKEND=remote on that laptop).

    .venv/Scripts/python -m tools.cortex_server          # start the server
    .venv/Scripts/python -m tools.cortex_server --print  # just show the command

Settings come from .env / .env.local like everything else. Serving beyond this
machine (ALPHA_CORTEX_HOST=0.0.0.0) requires ALPHA_LLM_API_KEY, set in
.env.local on both laptops, never in the committed .env."""
from __future__ import annotations

import os
import subprocess
import sys

from Core.config import setting
from Core.paths import MODELS_DIR, ROOT

EXE = setting("ALPHA_CORTEX_SERVER_EXE", os.path.join("tools", "llama.cpp", "llama-server.exe"),
              "llama-server executable (relative to the project, or a full path).")
MODEL = setting("ALPHA_CORTEX_MODEL", "Qwen3.5-9B-Q4_K_M.gguf", "GGUF the cortex server loads from models/.")
HOST = setting("ALPHA_CORTEX_HOST", "0.0.0.0", "Address the cortex server listens on (0.0.0.0 = the LAN).")
PORT = setting("ALPHA_CORTEX_PORT", 8080, "Port the cortex server listens on.")
CONTEXT = setting("ALPHA_CORTEX_CONTEXT", 8192, "Context window the cortex server allocates (tokens).")
GPU_LAYERS = setting("ALPHA_CORTEX_GPU_LAYERS", 99, "Model layers the cortex server puts on the GPU.")
MMPROJ = setting("ALPHA_CORTEX_MMPROJ", "auto",
                 "Vision projector GGUF for the cortex: auto (an mmproj*.gguf beside the model), a file name/path, or none.")
API_KEY = setting("ALPHA_LLM_API_KEY", "", "API key for the llama-server cortex; keep it in .env.local.")
TEMPLATE = setting("ALPHA_CORTEX_TEMPLATE", "auto",
                   "Chat template the cortex server uses: auto (chosen from the model's own header), embedded, a llama.cpp built-in name, or a .jinja path.")

DEFAULT_TEMPLATE_ARGS = ["--jinja", "--reasoning-format", "deepseek"]


def template_args(model: str, choice: str = "auto") -> tuple[list[str], str]:
    """llama-server flags for the chat template, and a line saying why."""
    from herzian.instruments import templates
    choice = (choice or "auto").strip()
    if choice.lower() == "embedded":
        return list(DEFAULT_TEMPLATE_ARGS), "the model's own template"
    if choice.lower().endswith(".jinja"):
        return ["--jinja", "--chat-template-file", choice], f"template file {choice}"
    if choice.lower() != "auto":
        return ["--chat-template", choice], f"llama.cpp built-in template {choice}"
    if not os.path.isfile(model):
        return list(DEFAULT_TEMPLATE_ARGS), "model file not found: the model's own template"
    fp, _ = templates.from_gguf(model)
    plan = templates.candidates(fp)[0]
    return plan.server_args(), f"{fp.family}: {plan.reason}"


def find_mmproj(model: str, choice: str = "auto") -> str | None:
    """The vision projector to load with the model (so a vision model like Qwen3.5-9B can see images)."""
    choice = (choice or "auto").strip()
    if choice.lower() == "none":
        return None
    d = os.path.dirname(model)
    if choice.lower() != "auto":
        p = choice if os.path.isabs(choice) else os.path.join(d, choice)
        return p if os.path.isfile(p) else None
    stem = os.path.basename(model).split("-Q")[0].split(".gguf")[0].lower()
    found = [x for x in os.listdir(d) if "mmproj" in x.lower() and x.lower().endswith(".gguf")] if os.path.isdir(d) else []
    found.sort(key=lambda x: (stem not in x.lower(), x))      # the one named for this model first
    return os.path.join(d, found[0]) if found else None


def build_command(*, exe, model, host, port, context, gpu_layers, api_key, mmproj=None, template=None) -> list[str]:
    if host not in ("127.0.0.1", "localhost") and not api_key:
        raise ValueError("serving the cortex to the network needs an API key "
                         "(set ALPHA_LLM_API_KEY in .env.local on both laptops)")
    cmd = [exe, "-m", model, "--host", host, "--port", str(port), "-c", str(context),
           "-ngl", str(gpu_layers), "--parallel", "1",
           *(DEFAULT_TEMPLATE_ARGS if template is None else template), "--alias", os.path.basename(model)]
    if mmproj:
        cmd += ["--mmproj", mmproj]
    if api_key:
        cmd += ["--api-key", api_key]
    return cmd


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    exe = EXE if os.path.isabs(EXE) else os.path.join(ROOT, EXE)
    model = MODEL if os.path.isabs(MODEL) else os.path.join(MODELS_DIR, MODEL)
    targs, why = template_args(model, TEMPLATE)
    print(f"chat template: {why}", file=sys.stderr)
    cmd = build_command(exe=exe, model=model, host=HOST, port=PORT, context=CONTEXT,
                        gpu_layers=GPU_LAYERS, api_key=API_KEY, mmproj=find_mmproj(model, MMPROJ), template=targs)
    if "--mmproj" not in cmd:
        print("no vision projector (mmproj*.gguf) beside the model: the cortex cannot see images", file=sys.stderr)
    shown = [("<key>" if i and cmd[i - 1] == "--api-key" else c) for i, c in enumerate(cmd)]
    print(" ".join(shown), flush=True)
    if "--print" in argv:
        return 0
    for path, what in ((exe, "llama-server"), (model, "model")):
        if not os.path.isfile(path):
            print(f"missing {what}: {path}", file=sys.stderr)
            return 2
    return subprocess.call(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
