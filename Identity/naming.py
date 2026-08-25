"""
Name generation — a name nobody assigned from a list, assembled from phonemes so
the space of possible names is effectively open. Two syllables, occasionally a
third, built from consonant onsets, vowel nuclei, and light codas, then tidied so
it's pronounceable. Seeded by the identity's rng, so a given seed always yields
the same name (Alpha is born once and keeps its name).
"""

from __future__ import annotations

import random

_ONSETS = ["b", "c", "d", "f", "k", "l", "m", "n", "r", "s", "t", "v", "z",
           "th", "br", "dr", "el", "ka", "sa", "ta", "va", "ny", "ly", "or"]
_NUCLEI = ["a", "e", "i", "o", "u", "ae", "ia", "io", "ea", "ei"]
_CODAS = ["n", "l", "r", "s", "th", "x", "ra", "na", "el", "is", "on", "a", ""]


def generate_name(rng: random.Random) -> str:
    syllables = rng.choice([2, 2, 2, 3])
    parts = []
    for i in range(syllables):
        onset = rng.choice(_ONSETS)
        nucleus = rng.choice(_NUCLEI)
        coda = rng.choice(_CODAS) if i == syllables - 1 else rng.choice(["", "", "n", "l", "r"])
        parts.append(onset + nucleus + coda)
    name = "".join(parts)
    # Tidy: collapse triple letters, avoid awkward endings.
    name = _collapse_repeats(name)
    return name[:1].upper() + name[1:]


def _collapse_repeats(s: str) -> str:
    out = []
    for ch in s:
        if len(out) >= 2 and out[-1] == ch and out[-2] == ch:
            continue
        out.append(ch)
    return "".join(out)
