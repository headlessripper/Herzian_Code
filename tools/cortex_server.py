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
API_KEY = setting("ALPHA_LLM_API_KEY", "", "API key for the llama-server cortex; keep it in .env.local.")


def build_command(*, exe, model, host, port, context, gpu_layers, api_key) -> list[str]:
    if host not in ("127.0.0.1", "localhost") and not api_key:
        raise ValueError("serving the cortex to the network needs an API key "
                         "(set ALPHA_LLM_API_KEY in .env.local on both laptops)")
    cmd = [exe, "-m", model, "--host", host, "--port", str(port), "-c", str(context),
           "-ngl", str(gpu_layers), "--parallel", "1", "--jinja",
           "--reasoning-format", "deepseek", "--alias", os.path.basename(model)]
    if api_key:
        cmd += ["--api-key", api_key]
    return cmd


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    exe = EXE if os.path.isabs(EXE) else os.path.join(ROOT, EXE)
    model = MODEL if os.path.isabs(MODEL) else os.path.join(MODELS_DIR, MODEL)
    cmd = build_command(exe=exe, model=model, host=HOST, port=PORT, context=CONTEXT,
                        gpu_layers=GPU_LAYERS, api_key=API_KEY)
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
