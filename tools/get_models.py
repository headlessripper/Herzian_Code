"""Download the specialist models into models/ (they are not in git): the same pinned, checksummed files the
installed app downloads on its first launch (herzian/models/bundled.py FIRST_RUN).

    .venv/Scripts/python -m tools.get_models
"""
from __future__ import annotations

import os

from Core.paths import MODELS_DIR


def main() -> int:
    from herzian.models.bundled import FIRST_RUN, fetch
    for p in FIRST_RUN:
        if os.path.isfile(os.path.join(MODELS_DIR, p.file)):
            print("have", p.file)
            continue
        print(f"downloading {p.file} ({p.size / 1e6:.0f} MB)", flush=True)
        fetch(p, MODELS_DIR, lambda n, p=p: print(f"\r  {n * 100 // p.size}%", end="", flush=True))
        print()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
