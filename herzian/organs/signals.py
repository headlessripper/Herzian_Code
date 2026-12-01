"""Operational signals of a job (replacing the retired Emotion drive): Health, Risk, Regulation.

  Health      how the job is going: a running score from check outcomes (an expected pass that
              failed is negative); `negative_run` counts failures in a row.
  Risk        how careful the job should be: rises with hazards the world model sees and with
              surprising outcomes, decays when things go as predicted.
  Regulation  how the job adjusts its strategy. It chooses between proceeding, verifying more
              and changing strategy. The choice is learned: each (risk level, strategy)
              pair keeps a value updated from Reward, so a strategy that does not pay stops
              being chosen. Repeating the same failing strategy is what it learns away from
              (no thrashing in retry loops).
"""
from __future__ import annotations

from dataclasses import dataclass, field

from Core.config import setting

from .store import load_json, save_json

RISK_DECAY = setting("ALPHA_AC_RISK_DECAY", 0.6, "How much of a job's risk level remains after an unsurprising event.")
RISK_HIGH = setting("ALPHA_AC_RISK_HIGH", 0.5, "Risk level at which a job counts as high-risk.")
REGULATION_RATE = setting("ALPHA_AC_REGULATION_RATE", 0.3, "Learning rate of the regulation value table.")
REGULATION_PRIOR = setting("ALPHA_AC_REGULATION_PRIOR", 0.5, "Starting value of a strategy never tried.")

STRATEGIES = ("proceed", "verify_more", "change_strategy")


@dataclass
class Health:
    valence: float = 0.0
    negative_run: int = 0

    def register(self, expected_ok: bool, observed_ok: bool, significance: float = 1.0) -> float:
        """Signed surprise: negative when things went worse than expected."""
        s = (1.0 if observed_ok else 0.0) - (1.0 if expected_ok else 0.5)
        s *= significance
        self.valence = 0.7 * self.valence + 0.3 * s
        self.negative_run = self.negative_run + 1 if s < 0 else 0
        return s


@dataclass
class Risk:
    level: float = 0.0

    def update(self, surprise: float) -> float:
        self.level = min(1.0, self.level * RISK_DECAY + abs(surprise) * (1 - RISK_DECAY))
        return self.level

    def bucket(self) -> str:
        return "high" if self.level >= RISK_HIGH else "low"


@dataclass
class Regulation:
    path: str | None = None
    values: dict = field(default_factory=dict)        # "bucket|strategy" -> value
    counts: dict = field(default_factory=dict)
    last: str = ""

    def __post_init__(self):
        if self.path:
            d = load_json(self.path, {})
            self.values, self.counts = d.get("values", {}), d.get("counts", {})

    def _v(self, bucket: str, s: str) -> float:
        return self.values.get(f"{bucket}|{s}", REGULATION_PRIOR + (0.05 if s == "proceed" and bucket == "low" else 0)
                               + (0.05 if s == "verify_more" and bucket == "high" else 0))

    def choose(self, risk: Risk, health: Health) -> str:
        """The best-valued strategy for this risk level. After a run of negative
        outcomes, a strategy that just failed is not chosen again (no thrashing)."""
        b = risk.bucket()
        options = list(STRATEGIES)
        if health.negative_run >= 2 and self.last in options and len(options) > 1:
            options.remove(self.last)
        best = max(options, key=lambda s: (self._v(b, s), -STRATEGIES.index(s)))
        self.last = best
        return best

    def learn(self, bucket: str, strategy: str, reward: float) -> None:
        k = f"{bucket}|{strategy}"
        v = self._v(bucket, strategy)
        r = max(-1.0, min(1.0, reward))
        self.values[k] = round(v + REGULATION_RATE * ((r + 1) / 2 - v), 4)
        self.counts[k] = self.counts.get(k, 0) + 1
        if self.path:
            save_json(self.path, {"values": self.values, "counts": self.counts})


def strategy_text(strategy: str) -> str:
    """How a regulated strategy changes the review step."""
    if strategy == "verify_more":
        return "Run the whole test suite again and read every file you changed before you finish."
    if strategy == "change_strategy":
        return ("Your recent approaches led to surprises. Re-read the code you depend on and consider a "
                "different way to make the change, rather than retrying the same one.")
    return ""
