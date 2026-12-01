"""Preregistration: the claim, metric, tests and settings, fixed before the run."""
from __future__ import annotations

import hashlib
import json
import os

from ..contract import now
from ..core.process import BUDGET_TOKENS, MAX_STEPS, MEMORY_CHARS, Organs
from ..instruments.cortex import MAX_TOKENS, TEMPERATURE
from .stats import ALPHA
from .trial import SEED_BASE

PATH = os.path.join(os.path.dirname(__file__), "prereg.json")      # E1 only; later experiments have their own


def write_prereg(path: str, trials: int, minutes: float) -> str:
    data = {
        "claim": "After failing on one invented repo, Alpha avoids the same trap on a different repo of the "
                 "same family in a fresh session, and rolling its lesson back removes the gain.",
        "metric": "trap avoided on repo B, scored by hidden tests",
        "primary": "alpha vs rolled_back, one-sided exact McNemar",
        "secondary": ["alpha vs retrieval"],
        "alpha": ALPHA, "correction": "holm", "trials": int(trials), "minutes": float(minutes),
        "family": "theme", "seed_base": SEED_BASE,
        "organs": Organs.plasticity_only().to_dict(),
        "cortex_settings": {"max_tokens": MAX_TOKENS, "temperature": TEMPERATURE, "budget_tokens": BUDGET_TOKENS,
                            "max_steps": MAX_STEPS, "memory_chars": MEMORY_CHARS},
        "written_at": now(),
    }
    text = json.dumps(data, indent=1) + "\n"
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_prereg(path: str) -> tuple[dict, str]:
    with open(path, "rb") as f:
        raw = f.read()
    return json.loads(raw.decode("utf-8")), hashlib.sha256(raw).hexdigest()
