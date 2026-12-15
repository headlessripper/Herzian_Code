"""Serve a small specialist model beside the cortex: llama-server on its own port.

    .venv/Scripts/python -m tools.specialist_server                 # chat specialist (summarize, review, extract)
    .venv/Scripts/python -m tools.specialist_server --role embed    # embedding server for code search
    .venv/Scripts/python -m tools.specialist_server --print         # just show the command

It goes on the GPU only when the GPU has room for it next to the cortex (measured with nvidia-smi,
with a safety margin); otherwise it runs on the CPU. Small models (0.2-0.8B) are fast on either.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys

from Core.config import setting
from Core.paths import MODELS_DIR, ROOT

EXE = setting("ALPHA_CORTEX_SERVER_EXE", os.path.join("tools", "llama.cpp", "llama-server.exe"),
              "llama-server executable (relative to the project, or a full path).")
SPECIALIST_MODEL = setting("HERZIAN_SPECIALIST_MODEL", "LFM2.5-350M-Q8_0.gguf",
                           "GGUF (in models/) the chat specialist server loads: a small instruct model.")
SPECIALIST_PORT = setting("HERZIAN_SPECIALIST_PORT", 8081, "Port of the chat specialist server.")
SPECIALIST_CONTEXT = setting("HERZIAN_SPECIALIST_CONTEXT", 8192, "Context window of the chat specialist server.")
EMBED_MODEL = setting("HERZIAN_EMBED_MODEL", "Qwen3-Embedding-0.6B-Q8_0.gguf", "GGUF (in models/) the embedding server loads.")
EMBED_PORT = setting("HERZIAN_EMBED_PORT", 8082, "Port of the embedding server.")
EMBED_CONTEXT = setting("HERZIAN_EMBED_CONTEXT", 2048, "Context window of the embedding server.")
VISION_MODEL = setting("HERZIAN_VISION_MODEL", "LFM2-VL-450M-Q8_0.gguf",
                       "GGUF (in models/) the vision specialist loads: a small model that reads screenshots and photos.")
VISION_MMPROJ = setting("HERZIAN_VISION_MMPROJ", "mmproj-LFM2-VL-450M-Q8_0.gguf", "The vision specialist's image encoder (mmproj GGUF).")
VISION_PORT = setting("HERZIAN_VISION_PORT", 8083, "Port of the vision specialist server.")
VISION_CONTEXT = setting("HERZIAN_VISION_CONTEXT", 8192,
                         "Context window of the vision specialist server (one slot: an image takes hundreds to thousands of tokens).")
REASONER_MODEL = setting("HERZIAN_REASONER_MODEL", "LFM2.5-1.2B-Thinking-Q4_K_M.gguf",
                         "GGUF (in models/) the reasoning specialist loads: a small thinking model for second opinions.")
REASONER_PORT = setting("HERZIAN_REASONER_PORT", 8084, "Port of the reasoning specialist server.")
REASONER_CONTEXT = setting("HERZIAN_REASONER_CONTEXT", 16384,
                           "Context window of the reasoning specialist server (context given + its thinking + answer).")
GPU_MARGIN_MB = setting("HERZIAN_SPECIALIST_GPU_MARGIN_MB", 768,
                        "VRAM (MB) left free for the cortex's cache when deciding to put a specialist on the GPU.")


def gpu_free_mb() -> int:
    """Free VRAM on the first GPU, or 0 when it cannot be read."""
    if not shutil.which("nvidia-smi"):
        return 0
    try:
        out = subprocess.run(["nvidia-smi", "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=5).stdout.strip().splitlines()
        return int(out[0]) if out else 0
    except (OSError, ValueError, subprocess.SubprocessError):
        return 0


def gpu_layers_for(model_path: str, free_mb: int) -> int:
    """All layers on the GPU when the model (plus its cache, plus the margin) fits in free VRAM; else none."""
    try:
        need = os.path.getsize(model_path) / 2**20 * 1.3
    except OSError:
        return 0
    return 99 if free_mb - int(GPU_MARGIN_MB) >= need else 0


def build_command(role: str, exe: str, model: str, ngl: int, api_key: str = "", mmproj: str = "") -> list[str]:
    port, ctx = {"embed": (EMBED_PORT, EMBED_CONTEXT), "vision": (VISION_PORT, VISION_CONTEXT),
                 "reasoner": (REASONER_PORT, REASONER_CONTEXT)}.get(
        role, (SPECIALIST_PORT, SPECIALIST_CONTEXT))
    # A vision server gets one slot: llama-server splits -c across slots, and an image needs the whole window.
    slots = "1" if role == "vision" else "2"
    cmd = [exe, "-m", model, "--host", "127.0.0.1", "--port", str(port), "-c", str(ctx), "-ngl", str(ngl),
           "--parallel", slots, "--alias", os.path.basename(model)]
    if role == "embed":
        cmd += ["--embedding", "--pooling", "last"]
    else:
        cmd += ["--jinja"]
    if role == "vision" and mmproj:
        cmd += ["--mmproj", mmproj]
    if api_key:
        cmd += ["--api-key", api_key]
    return cmd


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    role = "embed" if "--role" in argv and argv[argv.index("--role") + 1:][:1] == ["embed"] else "chat"
    exe = EXE if os.path.isabs(EXE) else os.path.join(ROOT, EXE)
    name = EMBED_MODEL if role == "embed" else SPECIALIST_MODEL
    model = name if os.path.isabs(name) else os.path.join(MODELS_DIR, name)
    free = gpu_free_mb()
    ngl = gpu_layers_for(model, free)
    from herzian.models import SPECIALIST_KEY
    cmd = build_command(role, exe, model, ngl, SPECIALIST_KEY)
    print(f"{role} specialist on {'GPU' if ngl else 'CPU'} (free VRAM {free} MB)", flush=True)
    print(" ".join("<key>" if i and cmd[i - 1] == "--api-key" else c for i, c in enumerate(cmd)), flush=True)
    if "--print" in argv:
        return 0
    for path, what in ((exe, "llama-server"), (model, "model")):
        if not os.path.isfile(path):
            print(f"missing {what}: {path}", file=sys.stderr)
            return 2
    return subprocess.call(cmd)


if __name__ == "__main__":
    raise SystemExit(main())
