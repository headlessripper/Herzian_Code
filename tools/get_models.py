"""Download the specialist model files into models/ (they are not in git).

    .venv/Scripts/python -m tools.get_models
"""
from __future__ import annotations

import os

from Core.paths import MODELS_DIR

FILES = [("LiquidAI/LFM2.5-350M-GGUF", "LFM2.5-350M-Q8_0.gguf"),
         ("Qwen/Qwen3-Embedding-0.6B-GGUF", "Qwen3-Embedding-0.6B-Q8_0.gguf")]


def main() -> int:
    os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
    from huggingface_hub import hf_hub_download
    os.makedirs(MODELS_DIR, exist_ok=True)
    for repo, name in FILES:
        if os.path.isfile(os.path.join(MODELS_DIR, name)):
            print("have", name)
            continue
        print("downloading", name, flush=True)
        hf_hub_download(repo, name, local_dir=MODELS_DIR)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
