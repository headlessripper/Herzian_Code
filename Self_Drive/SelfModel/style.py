"""How someone writes: a small fingerprint per message (Phase 15-C).

Recognising a person by their writing is like recognising a voice: one short
message says little, a few say a lot. Each message becomes a vector of habits
(casing, punctuation, apostrophes, "u" for you, emoji, length); each person
keeps a running mean and variance, and a message scores by how typical it is
for them."""
from __future__ import annotations

import math
import re

# Habits of a writer, not of a message's content (a question mark says what is
# being asked, not who is asking, so it is not here).
FEATURES = ("lower_start", "end_punct", "no_apostrophe", "u_for_you", "emoji", "stretched",
            "words", "word_len", "commas")
_DROPPED = re.compile(r"\b(dont|im|its|cant|wont|didnt|isnt|ive|youre|thats|whats|doesnt|ill)\b", re.IGNORECASE)
_KEPT = re.compile(r"\b(don't|i'm|it's|can't|won't|didn't|isn't|i've|you're|that's|what's|doesn't|i'll)\b",
                   re.IGNORECASE)
_U = re.compile(r"\b(u|ur|r|pls|plz|thx|lol|abt)\b", re.IGNORECASE)
_EMOJI = re.compile("[\U0001F300-\U0001FAFF☀-➿]|:\\)|:\\(|:D|xD", re.UNICODE)
_STRETCH = re.compile(r"([a-zA-Z])\1\1")
VAR_FLOOR = 0.05
LOG2PI = math.log(2 * math.pi)


def features(text: str) -> list[float]:
    t = (text or "").strip()
    words = re.findall(r"[A-Za-z']+", t)
    n = max(1, len(words))
    dropped, kept = len(_DROPPED.findall(t)), len(_KEPT.findall(t))
    first = next((c for c in t if c.isalpha()), "")
    return [
        1.0 if first and first.islower() else 0.0,
        1.0 if t[-1:] in ".!?" else 0.0,
        dropped / (dropped + kept) if dropped + kept else 0.5,
        min(1.0, len(_U.findall(t)) / n * 5),
        1.0 if _EMOJI.search(t) else 0.0,
        1.0 if _STRETCH.search(t) else 0.0,
        min(1.0, math.log1p(len(words)) / math.log1p(40)),
        min(1.0, (sum(len(w) for w in words) / n) / 8.0),
        min(1.0, t.count(",") / n * 5),
    ]


class StyleStats:
    """Running mean and variance of one person's messages (Welford)."""

    def __init__(self, n: int = 0, mean=None, m2=None):
        k = len(FEATURES)
        self.n = n
        self.mean = list(mean) if mean else [0.0] * k
        self.m2 = list(m2) if m2 else [0.0] * k

    def add(self, x: list[float]) -> None:
        self.n += 1
        for i, v in enumerate(x):
            d = v - self.mean[i]
            self.mean[i] += d / self.n
            self.m2[i] += d * (v - self.mean[i])

    def var(self, widen: float = 1.0) -> list[float]:
        return [max(VAR_FLOOR, (m / (self.n - 1) if self.n > 1 else 0.25)) * widen for m in self.m2]

    def loglik(self, x: list[float], widen: float = 1.0) -> float:
        """Mean per-feature Gaussian log-likelihood of a message."""
        var = self.var(widen)
        return sum(-0.5 * (LOG2PI + math.log(v) + (xi - m) ** 2 / v)
                   for xi, m, v in zip(x, self.mean, var)) / len(x)

    def to_dict(self) -> dict:
        return {"n": self.n, "mean": self.mean, "m2": self.m2}

    @classmethod
    def from_dict(cls, d: dict | None) -> "StyleStats":
        d = d or {}
        k = len(FEATURES)
        mean, m2 = d.get("mean"), d.get("m2")
        ok = isinstance(mean, list) and len(mean) == k and isinstance(m2, list) and len(m2) == k
        return cls(int(d.get("n", 0)) if ok else 0, mean if ok else None, m2 if ok else None)
