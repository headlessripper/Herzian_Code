"""One-time quarantine of corrupt persisted state. Backs everything up, drops
unreadable autobiography chapters / self_narrative / gists, keeps valid graph
data. Reversible: nothing is deleted without a timestamped backup first."""

from __future__ import annotations

import json, os, re, shutil, time

_STATE = ["alpha_autobiography.json", "alpha_identity.json"]


def is_corrupt(text) -> bool:
    if not isinstance(text, str) or not text.strip():
        return True
    words = re.findall(r"[A-Za-z]{2,}", text)
    if len(words) < 3:
        return True
    letters = sum(c.isalpha() for c in text)
    ratio = letters / max(1, len(text))
    return ratio < 0.6                     # too much punctuation/whitespace/garbage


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
        print("dry run — pass --apply to write. Files:", _STATE)


if __name__ == "__main__":
    import sys
    main(apply="--apply" in sys.argv)
