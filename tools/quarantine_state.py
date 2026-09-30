"""One-time quarantine of corrupt persisted state. Backs everything up, drops
unreadable autobiography chapters / self_narrative / gists, keeps valid graph
data. Reversible: nothing is deleted without a timestamped backup first."""

from __future__ import annotations

import json, os, re, shutil, sys, time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from Core.config import setting  # noqa: E402

_STATE = ["alpha_autobiography.json", "alpha_identity.json"]

MIN_WORDS = setting("ALPHA_QUARANTINE_MIN_WORDS", 3, "Word-shaped tokens a text needs to count as prose.")
MIN_WORD_FRACTION = setting("ALPHA_QUARANTINE_MIN_WORD_FRACTION", 0.55,
                            "Share of word-shaped tokens below which text counts as corrupt.")


_ALPHA_RUN = re.compile(r"[A-Za-z]{2,}")


def is_corrupt(text) -> bool:
    """Word-shape heuristic. Real prose survives punctuation, digits and
    symbols attached to words (dates, units, equations like "E=mc^2.");
    garbage text is dominated by tokens with no real alphabetic run in them
    (stray punctuation, single letters, fragment noise).

    Tokenize on whitespace. A token is "word-shaped" if it contains a run of
    at least 2 consecutive alphabetic characters anywhere in it (so "On",
    "learned", "relativity:", and "E=mc^2." all count; "=2", ".", "-", "a"
    do not). Too few word-shaped tokens, or too low a fraction of them among
    all tokens, means the text is corrupt. Fail-soft: non-str/empty -> True."""
    if not isinstance(text, str) or not text.strip():
        return True
    tokens = text.split()
    if not tokens:
        return True
    word_shaped = [t for t in tokens if _ALPHA_RUN.search(t)]
    if len(word_shaped) < MIN_WORDS:
        return True
    fraction = len(word_shaped) / len(tokens)
    return fraction < MIN_WORD_FRACTION    # too much punctuation/symbol/fragment noise


def clean_autobiography(path) -> int:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    chapters = data.get("chapters", [])
    good = [c for c in chapters if not is_corrupt(c.get("text"))]
    data["chapters"] = good
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=2)
    return len(good)


def clean_self_narrative(path) -> bool:
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    if is_corrupt(data.get("self_narrative")):
        data["self_narrative"] = ""        # regenerates under appraisal
        with open(path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
        return True
    return False


def main(apply=False):
    stamp = time.strftime("%Y%m%d_%H%M%S")
    backup = f"state_backup_{stamp}"
    if apply:
        os.makedirs(backup, exist_ok=True)
        for fn in _STATE:
            if os.path.exists(fn):
                shutil.copy2(fn, os.path.join(backup, fn))
        print(f"backup -> {backup}")
        if os.path.exists("alpha_autobiography.json"):
            print("autobiography chapters kept:", clean_autobiography("alpha_autobiography.json"))
        if os.path.exists("alpha_identity.json"):
            print("self_narrative cleared:", clean_self_narrative("alpha_identity.json"))
    else:
        print("dry run pass --apply to write. Files:", _STATE)


if __name__ == "__main__":
    import sys
    # Operates on the live state files, which live in <project>/state/.
    os.chdir(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "state"))
    main(apply="--apply" in sys.argv)
