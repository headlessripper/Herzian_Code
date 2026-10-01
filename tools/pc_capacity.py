"""Phase 7.6: is the predictive organ limited by its model class or by its inputs?

  python tools/pc_capacity.py                   # planted curricula (real embedder)
  python tools/pc_capacity.py --source live     # your conversation history
  python tools/pc_capacity.py --source replay   # the live organ's replay buffer
  python tools/pc_capacity.py --source live --state DIR   # a fork instead

Fits, on the first `split` of each sequence, and scores on the rest (never
trained on): a closed-form ridge regression (the best LINEAR map), a small
backprop MLP (a NONLINEAR map), each with and without a leaky history of
earlier turns, a nearest-neighbour recall, and the v2 and v3 organs. skill =
1 - err / err_best_trivial, where the trivial guess is the better of copy-last
and the training mean, so > 0 means it learned something beyond both.

Reading it: MLP well above ridge = nonlinearity pays; "+hist" above its plain
row = history pays; both near zero = nothing learnable in that data.
Read-only on the state it reads; never touches the live organ.
"""
from __future__ import annotations

import argparse
import os
import sys

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from Core.config import setting

SPLIT = setting("ALPHA_PC_CAP_SPLIT", 0.8, "Share of a sequence fit on (the rest is scored).")
RIDGE_LAMBDAS = setting("ALPHA_PC_CAP_RIDGE_LAMBDAS", [0.1, 1.0, 10.0, 100.0, 1000.0],
                        "Ridge penalties tried (picked on a validation slice of the training part).")
VAL_FRAC = setting("ALPHA_PC_CAP_VAL_FRACTION", 0.2,
                   "Share of the training part held back to pick ridge penalty / stop the MLP.")
MLP_HIDDEN = setting("ALPHA_PC_CAP_MLP_HIDDEN", [32, 256],
                     "Hidden sizes the reference MLP tries (picked on the validation slice).")
MLP_LR = setting("ALPHA_PC_CAP_MLP_LR", 0.001, "Reference MLP Adam learning rate.")
MLP_WD = setting("ALPHA_PC_CAP_MLP_WEIGHT_DECAY", [0.01, 1.0, 10.0],
                 "Weight decays the reference MLP tries (picked on the validation slice): small "
                 "data needs heavy decay or the MLP overfits.")
MLP_EPOCHS = setting("ALPHA_PC_CAP_MLP_EPOCHS", 2000, "Most full-batch epochs for the reference MLP.")
MLP_PATIENCE = setting("ALPHA_PC_CAP_MLP_PATIENCE", 100,
                       "Epochs without validation gain before the MLP stops.")
KNN_K = setting("ALPHA_PC_CAP_KNN_K", 5, "Neighbours the reference recall averages.")
HIST_DECAY = setting("ALPHA_PC_CAP_HISTORY_DECAY", 0.6, "Leaky history decay for the '+hist' inputs.")
MARGIN = setting("ALPHA_PC_CAP_MARGIN", 0.02, "Skill gap that counts as a real difference.")


# ---- data ---------------------------------------------------------------------
def with_history(cues, users, decay=HIST_DECAY):
    """Append, to each cue, a leaky average of the user turns BEFORE its own."""
    h = np.zeros_like(users[0])
    out = []
    for c, u in zip(cues, users):
        out.append(np.concatenate([c, h]))
        h = decay * h + (1.0 - decay) * u
    return out


def curricula_sets(embed):
    from ProvingGround import pc_curricula as pcc
    sets = {}
    for cid, gen in pcc.CURRICULA.items():
        ex = gen(pcc.STREAM_LEN, 0)
        users = [np.asarray(embed(u), dtype=np.float32) for u, _ in ex]
        replies = [np.asarray(embed(r), dtype=np.float32) for _, r in ex]
        sets[cid] = (users, replies)
    return sets


# ---- reference models ----------------------------------------------------------
def _standardize(Xtr, *others):
    mu, sd = Xtr.mean(0), Xtr.std(0) + 1e-6
    return [(X - mu) / sd for X in (Xtr, *others)]


def ridge(Xtr, Ytr, Xte):
    """Closed-form ridge on standardised inputs, predicting Y - mean(Y)."""
    def fit(X, Y, lam):
        Xs, = _standardize(X)
        n = len(X)
        # dual form: cheap when there are fewer rows than features
        A = Xs @ Xs.T + lam * np.eye(n)
        return np.linalg.solve(A, Y - Y.mean(0))
    def pred(X, Y, alpha, Xq):
        mu, sd = X.mean(0), X.std(0) + 1e-6
        return ((Xq - mu) / sd) @ ((X - mu) / sd).T @ alpha + Y.mean(0)
    nv = max(1, int(len(Xtr) * VAL_FRAC))
    Xa, Ya, Xv, Yv = Xtr[:-nv], Ytr[:-nv], Xtr[-nv:], Ytr[-nv:]
    best = min(RIDGE_LAMBDAS, key=lambda lam: np.linalg.norm(
        pred(Xa, Ya, fit(Xa, Ya, lam), Xv) - Yv))
    return pred(Xtr, Ytr, fit(Xtr, Ytr, best), Xte)


def mlp(Xtr, Ytr, Xte, seed=0):
    """One tanh hidden layer, backprop + AdamW, early-stopped on a validation
    slice; the hidden size and weight decay are picked on that slice too."""
    fits = [_mlp_fit(Xtr, Ytr, Xte, h, wd, seed) for h in MLP_HIDDEN for wd in MLP_WD]
    return min(fits, key=lambda f: f[0])[1]


def _mlp_fit(Xtr, Ytr, Xte, hidden, wd, seed):
    import torch
    torch.manual_seed(seed)
    Xs, Xq = _standardize(Xtr, Xte)
    ym = Ytr.mean(0)
    nv = max(1, int(len(Xtr) * VAL_FRAC))
    T = lambda a: torch.tensor(np.asarray(a), dtype=torch.float32)
    Xa, Ya, Xv, Yv = T(Xs[:-nv]), T(Ytr[:-nv] - ym), T(Xs[-nv:]), T(Ytr[-nv:] - ym)
    net = torch.nn.Sequential(torch.nn.Linear(Xs.shape[1], int(hidden)), torch.nn.Tanh(),
                              torch.nn.Linear(int(hidden), Ytr.shape[1]))
    opt = torch.optim.AdamW(net.parameters(), lr=MLP_LR, weight_decay=float(wd))
    best, best_state, wait = float("inf"), None, 0
    for _ in range(MLP_EPOCHS):
        opt.zero_grad()
        loss = ((net(Xa) - Ya) ** 2).sum(1).mean()
        loss.backward()
        opt.step()
        with torch.no_grad():
            v = float(((net(Xv) - Yv) ** 2).sum(1).mean())
        if v < best - 1e-9:
            best, best_state, wait = v, [p.detach().clone() for p in net.parameters()], 0
        else:
            wait += 1
            if wait > MLP_PATIENCE:
                break
    with torch.no_grad():
        for p, b in zip(net.parameters(), best_state):
            p.copy_(b)
        return best, net(T(Xq)).numpy() + ym


def knn(Xtr, Ytr, Xte, k=KNN_K):
    Xs, Xq = _standardize(Xtr, Xte)
    unit = lambda A: A / (np.linalg.norm(A, axis=1, keepdims=True) + 1e-9)
    sims = unit(Xq) @ unit(Xs).T
    top = np.argsort(-sims, axis=1)[:, :min(k, len(Xtr))]
    return np.stack([Ytr[t].mean(0) for t in top])


# ---- scoring ---------------------------------------------------------------------
def score(users, replies=None, split=SPLIT, organs=True) -> dict:
    """Every contestant's held-out skill over the best trivial guess."""
    users = [np.asarray(u, dtype=np.float32) for u in users]
    dim = users[0].size
    if replies is not None:
        cues = [np.concatenate([u, r]) for u, r in zip(users[:-1], replies[:-1])]
    else:
        cues = list(users[:-1])
    targets = users[1:]
    hcues = with_history(cues, users[:-1])
    cut = max(3, int(round(len(targets) * split)))
    if len(targets) - cut < 1:
        raise ValueError("sequence too short to split")
    Y = np.stack(targets)
    Ytr, Yte = Y[:cut], Y[cut:]
    err = lambda P: float(np.linalg.norm(Yte - P, axis=1).sum())
    e_copy = err(np.stack([c[:dim] for c in cues[cut:]]))
    e_mean = err(np.broadcast_to(Ytr.mean(0), Yte.shape))
    base = min(e_copy, e_mean)
    sk = lambda e: (1.0 - e / base) if base > 1e-12 else None
    X, H = np.stack(cues), np.stack(hcues)
    out = {"n_train": cut, "n_test": len(Yte), "trivial": "copy" if e_copy < e_mean else "mean"}
    out["ridge"] = sk(err(ridge(X[:cut], Ytr, X[cut:])))
    out["ridge+hist"] = sk(err(ridge(H[:cut], Ytr, H[cut:])))
    out["mlp"] = sk(err(mlp(X[:cut], Ytr, X[cut:])))
    out["mlp+hist"] = sk(err(mlp(H[:cut], Ytr, H[cut:])))
    out["knn"] = sk(err(knn(X[:cut], Ytr, X[cut:])))
    if organs:
        for name in ("pc_v2", "pc_v3"):
            out[name] = sk(err(_organ_preds(name, cues, targets, cut, dim, replies is not None)))
    return out


def _organ_preds(name, cues, targets, cut, dim, reply_aware):
    from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory, V2_PROFILE
    sizes = [cues[0].size, 256, 128, dim]
    kw = {**V2_PROFILE} if name == "pc_v2" else {}
    kw["heldout_frac"] = 0.0
    net = PredictiveCodingMemory(device="cpu", sizes=sizes, **kw)
    for c, t in zip(cues[:cut], targets[:cut]):
        net.learn(c, t)
    net.replay(budget_s=30.0)
    preds = []
    for c, t in zip(cues[cut:], targets[cut:]):
        preds.append(net.predict(c))
        net._track_history(c[:dim])           # keep its history moving, never its weights
        net._track_topics(t)
    return np.stack(preds)


COLS = ["ridge", "ridge+hist", "mlp", "mlp+hist", "knn", "pc_v2", "pc_v3"]


def verdict(r: dict) -> str:
    g = lambda k: r.get(k) if r.get(k) is not None else float("-inf")
    lin, non = max(g("ridge"), g("ridge+hist")), max(g("mlp"), g("mlp+hist"))
    hist = max(g("ridge+hist") - g("ridge"), g("mlp+hist") - g("mlp"))
    best = max(g(k) for k in COLS)
    parts = []
    if best <= MARGIN:
        return "nothing learnable beyond the trivial guess"
    parts.append("nonlinearity pays" if non > lin + MARGIN else "linear is enough")
    if hist > MARGIN:
        parts.append("history pays")
    return ", ".join(parts)


def main(argv=None) -> int:
    from Core.paths import state_dir as live_state_dir
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["curricula", "live", "replay"], default="curricula")
    ap.add_argument("--state", default=None, help="state dir to read (default: live)")
    ap.add_argument("--split", type=float, default=SPLIT)
    args = ap.parse_args(argv)
    fmt = lambda v: "   n/a" if v is None else f"{v:+.3f}"
    sets = {}
    if args.source == "replay":
        sd = args.state or live_state_dir()
        path = os.path.join(sd, "alpha_pc_net_replay.npz")
        if not os.path.exists(path):
            print(f"no replay buffer at {path}")
            return 2
        z = np.load(path, allow_pickle=False)
        cue, tgt = z["cue"].astype(np.float32), z["target"].astype(np.float32)
        print(f"{len(cue)} transitions in {path}")
        if len(cue) < 10:
            print("not enough transitions yet (need >= 10)")
            return 2
        # the stored user turns ARE the sequence: target i is cue i+1's turn
        sets["replay"] = ([c[: tgt.shape[1]] for c in cue] + [tgt[-1]], None)
    else:
        from Memory_Drive.GraphMemory.embeddings import get_default_embedder
        emb = get_default_embedder()
        if args.source == "live":
            from tools.pc_eval import history_texts
            sd = args.state or live_state_dir()
            texts, src = history_texts(sd)
            print(f"{len(texts)} turns from {src} in {sd}")
            if len(texts) < 10:
                print("not enough history yet (need >= 10 turns)")
                return 2
            sets["live"] = ([emb.embed(t) for t in texts], None)
        else:
            sets = curricula_sets(emb.embed)
    print(f"{'data':<18}" + "".join(f"{c:>12}" for c in COLS) + "   verdict")
    for name, (users, replies) in sets.items():
        r = score(users, replies, split=args.split)
        print(f"{name:<18}" + "".join(f"{fmt(r.get(c)):>12}" for c in COLS)
              + f"   {verdict(r)}  (train {r['n_train']}, test {r['n_test']}, "
                f"trivial={r['trivial']})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
