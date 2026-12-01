"""Fine-tune Needle 3 on Herzian's labelled routing messages (core/router_data.jsonl), so it can route
chat / investigate / plan / execute as a tool call instead of zero-shot (which scored 3/9).

    .venv/Scripts/python -m herzian.models.needle_tune data      # write the Cactus training file
    .venv/Scripts/python -m herzian.models.needle_tune train     # data + LoRA fine-tune + build a .cact
    .venv/Scripts/python -m herzian.models.needle_tune eval --weights PATH   # accuracy on the labelled set

Training needs `pip install "cactus-compute[train]"` (JAX; add `,gpu` for NVIDIA). When the .cact is
built, set ALPHA_AC_NEEDLE_ROUTER_WEIGHTS to it: the router then asks the tuned Needle whenever its
rules are unsure, before the embedding vote.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys

from Core.config import setting
from Core.paths import state_dir

NEEDLE_TUNE_LAYERS = setting("ALPHA_AC_NEEDLE_TUNE_LAYERS", 8, "Layers of Needle 3 the tuned router keeps (2-20; fewer is smaller and faster).")
NEEDLE_TUNE_EPOCHS = setting("ALPHA_AC_NEEDLE_TUNE_EPOCHS", 10, "Epochs of the LoRA fine-tune of the Needle router.")
NEEDLE_TUNE_HOLDOUT = setting("ALPHA_AC_NEEDLE_TUNE_HOLDOUT", 0.25, "Share of labelled messages held out of training to measure the tuned router.")

ROUTE_TOOLS = [
    {"name": "chat", "description": "Just talk: greetings, thanks, opinions, general questions not about this project's files.",
     "parameters": {"type": "object", "properties": {"topic": {"type": "string", "description": "what it is about"}}, "required": ["topic"]}},
    {"name": "investigate", "description": "Look into this project without changing it: explain code, find where something is, diagnose a failure, review.",
     "parameters": {"type": "object", "properties": {"question": {"type": "string", "description": "what to find out"}}, "required": ["question"]}},
    {"name": "plan", "description": "Design an approach or step-by-step plan before changing any files.",
     "parameters": {"type": "object", "properties": {"goal": {"type": "string", "description": "what to plan"}}, "required": ["goal"]}},
    {"name": "execute", "description": "Change the project: fix, implement, add, write, refactor, delete, run, install, commit.",
     "parameters": {"type": "object", "properties": {"task": {"type": "string", "description": "the work to do"}}, "required": ["task"]}},
]
ARG = {"chat": "topic", "investigate": "question", "plan": "goal", "execute": "task"}


def query_text(text: str, prev: str = "") -> str:
    return (f"Earlier reply: {' '.join(prev.split())[-200:]}\nMessage: {text}") if prev else text


def split(holdout: float | None = None, seed: int = 7) -> tuple[list[dict], list[dict]]:
    """Train / held-out, stratified by mode so each mode is measured."""
    import random
    from ..core.router import examples
    frac = float(NEEDLE_TUNE_HOLDOUT if holdout is None else holdout)
    rng = random.Random(seed)
    train, test = [], []
    for mode in ARG:
        rows = [d for d in examples() if d["mode"] == mode]
        rng.shuffle(rows)
        k = int(round(len(rows) * frac))
        test += rows[:k]
        train += rows[k:]
    return train, test


def build_data(path: str, rows_in: list[dict] | None = None) -> int:
    from ..core.router import examples
    rows = []
    for d in (rows_in if rows_in is not None else examples()):
        rows.append({"query": query_text(d["text"], d.get("prev", "")), "tools": ROUTE_TOOLS,
                     "answers": [{"name": d["mode"], "arguments": {ARG[d["mode"]]: d["text"][:200]}}],
                     "reasoning": f"This message is {d['mode']}."})
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        for r in rows:
            f.write(json.dumps(r) + "\n")
    return len(rows)


def _cactus() -> list[str]:
    exe = shutil.which("cactus")
    return [exe] if exe else [sys.executable, "-m", "cactus"]


def train(work: str) -> str:
    data = os.path.join(work, "router_train.jsonl")
    train_rows, test_rows = split()
    n = build_data(data, train_rows)
    with open(os.path.join(work, "router_holdout.json"), "w", encoding="utf-8", newline="") as f:
        json.dump(test_rows, f)
    print(f"{n} examples -> {data}", flush=True)
    adapter = os.path.join(work, "router_adapter.safetensors")
    out = os.path.join(work, f"needle_router_{int(NEEDLE_TUNE_LAYERS)}l.cact")
    env = dict(os.environ, CACTUS_TELEMETRY="0")
    for cmd in ([*_cactus(), "finetune", data, "--epochs", str(int(NEEDLE_TUNE_EPOCHS)), "--out", adapter],
                [*_cactus(), "build", "--lora", adapter, "--layers", str(int(NEEDLE_TUNE_LAYERS)), "--out", out]):
        print(" ".join(cmd), flush=True)
        if subprocess.call(cmd, env=env) != 0:
            raise SystemExit("cactus failed; is cactus-compute[train] installed?")
    print(f"built {out}\nset ALPHA_AC_NEEDLE_ROUTER_WEIGHTS={out} in .env.local", flush=True)
    return out


def evaluate(weights: str, work: str = "") -> dict:
    from ..core.router import NeedleClassifier, Router, examples
    clf = NeedleClassifier(weights)
    hold = os.path.join(work, "router_holdout.json") if work else ""
    held = bool(hold) and os.path.exists(hold)
    data = json.load(open(hold, encoding="utf-8")) if held else examples()
    right = work_right = rules_right = 0
    rules = Router(mode="rules")
    for d in data:
        mode, _conf = clf.classify(d["text"], d.get("prev", ""))
        right += mode == d["mode"]
        work_right += (mode == "execute") == (d["mode"] == "execute")
        rules_right += rules.route(d["text"], d.get("prev", "")).mode == d["mode"]
    n = len(data) or 1
    return {"n": len(data), "held_out": held, "needle_four_way": round(right / n, 3),
            "needle_work_vs_talk": round(work_right / n, 3), "rules_four_way_same_set": round(rules_right / n, 3)}


def main(argv=None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    work = os.path.join(state_dir(), "alpha_code", "needle")
    cmd = argv[0] if argv else ""
    if cmd == "data":
        print(build_data(os.path.join(work, "router_train.jsonl")), "examples written")
    elif cmd == "train":
        train(work)
    elif cmd == "eval" and "--weights" in argv:
        print(json.dumps(evaluate(argv[argv.index("--weights") + 1], work), indent=1))
    else:
        print(__doc__)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
