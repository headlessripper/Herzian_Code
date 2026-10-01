"""Phase 7.5 C0: does the predictive-coding organ learn anything beyond
"the next turn looks like the last one"?

  python tools/pc_eval.py                 # real history (telemetry, else episodic gists)
  python tools/pc_eval.py --state DIR     # a fork's history instead of live state

Trains a FRESH organ (never the live checkpoint) on the first 80% of the
chronological turn sequence, then scores the held-out 20% against two trivial
predictors: copy-last and the training mean. skill = 1 - err_organ / err_baseline,
so skill > 0 beats that baseline. The same is run on a shuffled sequence as a
control: order-free data should give skill ~ 0, so a real-history skill well
above the shuffled one is evidence the organ learned sequential structure.

Read-only on the state it reads. Import-light: numpy only at module scope; the
organ (torch) and embedder load inside main()/the default factory.
"""
from __future__ import annotations

import argparse
import os
import sqlite3
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def _default_net():
    from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory
    return PredictiveCodingMemory(device="cpu", heldout_frac=0.0)


def v1_net():
    """The 7.2 organ's dynamics: raw space, no delta, one step per turn at 0.2."""
    from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory, V2_PROFILE
    return PredictiveCodingMemory(device="cpu", **{**V2_PROFILE, "eta": 0.2}, delta=False,
                                  center=False, heldout_frac=0.0)


def v2_net():
    """The 7.5 organ: centred residual prediction, nothing v3 added."""
    from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory, V2_PROFILE
    return PredictiveCodingMemory(device="cpu", **V2_PROFILE, heldout_frac=0.0)


def evaluate(seq, split: float = 0.8, make_net=_default_net, epochs: int = 1,
             sleep: bool = False) -> dict:
    """Train on transitions inside the first `split` of `seq`, score the rest.
    `seq` is a list of equal-length vectors. `sleep` adds one replay pass over
    the training transitions (the v2 organ's consolidation). Returns skills vs
    copy-last and vs the training-target mean, plus sizes. Needs >= 4 vectors."""
    seq = [np.asarray(v, dtype=np.float32).ravel() for v in seq]
    if len(seq) < 4:
        raise ValueError("need at least 4 turns to split into train and test")
    cut = max(2, min(len(seq) - 2, int(round(len(seq) * split))))
    train = list(zip(seq[:cut - 1], seq[1:cut]))
    test = list(zip(seq[cut - 1:-1], seq[cut:]))
    net = make_net()
    for _ in range(max(1, epochs)):
        for c, t in train:
            net.learn(c, t)
    if sleep and hasattr(net, "replay"):
        net.replay(budget_s=30.0)
    mean = np.mean([t for _, t in train], axis=0)
    e_pc = e_copy = e_mean = 0.0
    for c, t in test:
        e_pc += float(np.linalg.norm(t - net.predict(c)))
        e_copy += float(np.linalg.norm(t - c))
        e_mean += float(np.linalg.norm(t - mean))
    skill = lambda base: (1.0 - e_pc / base) if base > 1e-12 else None
    return {"skill_copy": skill(e_copy), "skill_mean": skill(e_mean),
            "n_train": len(train), "n_test": len(test)}


def shuffled_control(seq, seed: int = 0, **kw) -> dict:
    """The same evaluation on a randomly reordered sequence (the control)."""
    rng = np.random.default_rng(seed)
    idx = rng.permutation(len(seq))
    return evaluate([seq[i] for i in idx], **kw)


def history_texts(state_dir: str) -> tuple[list[str], str]:
    """The chronological user-turn texts: telemetry's `turn` rows when there are
    enough, else the graph's observations (episode gists) by creation time."""
    from Core import telemetry
    rows = telemetry.read("turn", path=os.path.join(state_dir, "telemetry.sqlite"))
    texts = [r["user"] for r in rows if isinstance(r.get("user"), str) and r["user"].strip()]
    if len(texts) >= 10:
        return texts, "telemetry"
    db = os.path.join(state_dir, "alpha_graph_memory.sqlite")
    if not os.path.exists(db):
        return texts, "telemetry"
    conn = sqlite3.connect(f"file:{db}?mode=ro", uri=True)
    try:
        obs = [r[0] for r in conn.execute(
            "SELECT content FROM observations ORDER BY created, id")]
    finally:
        conn.close()
    return obs, "episodic gists"


def main(argv=None) -> int:
    from Core.paths import state_dir as live_state_dir
    ap = argparse.ArgumentParser()
    ap.add_argument("--state", default=None, help="state dir to read (default: live)")
    ap.add_argument("--split", type=float, default=0.8)
    ap.add_argument("--epochs", type=int, default=1)
    args = ap.parse_args(argv)
    sd = args.state or live_state_dir()
    texts, source = history_texts(sd)
    print(f"{len(texts)} turns from {source} in {sd}")
    if len(texts) < 4:
        print("not enough history yet (need >= 4 turns)")
        return 2
    from Memory_Drive.GraphMemory.embeddings import get_default_embedder
    emb = get_default_embedder()
    seq = [emb.embed(t) for t in texts]
    fmt = lambda v: "  n/a" if v is None else f"{v:+.3f}"
    print(f"{'organ':<22}{'order':<10}{'skill_copy':>12}{'skill_mean':>12}")
    rows = [("v1 (7.2 dynamics)", dict(make_net=v1_net)),
            ("v2 + sleep replay", dict(make_net=v2_net, sleep=True)),
            ("v3 online only", dict(make_net=_default_net)),
            ("v3 + sleep replay", dict(make_net=_default_net, sleep=True))]
    verdicts = {}
    for name, kw in rows:
        real = evaluate(seq, split=args.split, epochs=args.epochs, **kw)
        ctrl = shuffled_control(seq, split=args.split, epochs=args.epochs, **kw)
        for order, r in (("real", real), ("shuffled", ctrl)):
            print(f"{name:<22}{order:<10}{fmt(r['skill_copy']):>12}{fmt(r['skill_mean']):>12}")
        verdicts[name] = verdict(real, ctrl)
    print(f"(train {real['n_train']} transitions, test {real['n_test']})\n")
    for name, v in verdicts.items():
        print(f"{name}: {v}")
    return 0


def verdict(real: dict, ctrl: dict) -> str:
    """The C0 gate. Learning counts only if the organ beats BOTH trivial
    baselines on held-out history (a net that just outputs "an average turn"
    beats copy-last on jumpy data without learning any sequence) and does
    better on the real order than on the shuffled control."""
    skills = [s for s in (real["skill_copy"], real["skill_mean"]) if s is not None]
    if not skills:
        return "verdict: no usable baseline (degenerate history)."
    worst = min(skills)
    if worst <= 0:
        which = "running mean" if real["skill_mean"] == worst else "copy-last"
        return (f"verdict: NOT learning structure: loses to the {which} baseline "
                f"on held-out history ({worst:+.3f}).")
    ctrl_skills = [s for s in (ctrl["skill_copy"], ctrl["skill_mean"]) if s is not None]
    if ctrl_skills and worst <= min(ctrl_skills):
        return ("verdict: beats both baselines, but no better than on shuffled "
                "turns, so the gain is not sequential.")
    return (f"verdict: beats both baselines and the shuffled control ({worst:+.3f}): "
            f"the organ is learning sequential structure (on {real.get('n_test', '?')} "
            "held-out transitions; small samples are noisy).")


if __name__ == "__main__":
    raise SystemExit(main())
