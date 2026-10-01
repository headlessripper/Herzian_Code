"""Phase 7.6b: pretrain the predictive organ on other people's conversations.

  python tools/pc_pretrain.py prepare                       # all recommended sets (below)
  python tools/pc_pretrain.py prepare --source dailydialog  # one named set
  python tools/pc_pretrain.py prepare --source FILE_OR_DIR  # your own dialogues (repeatable)
  python tools/pc_pretrain.py eval                          # fresh organs: pretrained vs not

Named sets (downloaded into data/corpora on first use): dailydialog (13k
everyday chats, CC BY-NC-SA 4.0), topicalchat (8.6k open-domain chats,
CDLA-Sharing-1.0), empatheticdialogues (25k chats about feelings, CC BY-NC 4.0),
blendedskilltalk (7k chats mixing persona, empathy and knowledge; non-commercial
research). `recommended` = all four. Each set is embedded once and cached as
data/corpora/<set>.<model>.npz; the corpus file merges the sets asked for.

`prepare` reads dialogues, embeds every utterance with Alpha's own embedder
and writes the corpus file (ALPHA_PC_PRETRAIN_CORPUS, default
data/pc_corpus.npz; never committed). Alpha's organ then pretrains on it
during sleep, a time-boxed chunk per sleep until ALPHA_PC_PRETRAIN_EPOCHS
passes are done, and keeps rehearsing it in sleep replay (a share that shrinks
as your own history grows). Each chunk that hurts your own held-out turns is
rolled back. Prepare the corpus on the laptop that runs the mind.

Accepted sources: the DailyDialog zip (ConvLab's copy on Hugging Face), or any
.zip / .json / .jsonl / .txt holding dialogues: a JSON list (or dict) of
dialogues, each a list of utterances or an object with "turns" / "dialog" /
"dialogue" / "utterances" / "messages" / "content"; an utterance is a string or
an object with "utterance" / "text" / "message" / "value". A .txt is either
DailyDialog's one-dialogue-per-line "__eou__" format or blank-line-separated
dialogues with one utterance per line.

`eval` never touches live state: it trains fresh organs in memory and scores
them on held-out borrowed dialogues, the planted curricula, and (with >= 10
turns) your real history.
"""
from __future__ import annotations

import argparse
import io
import json
import os
import re
import sys
import tarfile
import time
import urllib.request
import zipfile
from collections import defaultdict

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from Core.config import setting
from Core.paths import ROOT
from Memory_Drive.Plasticity.predictive_coding import CORPUS

DAILYDIALOG_URL = setting("ALPHA_PC_DAILYDIALOG_URL",
                          "https://huggingface.co/datasets/ConvLab/dailydialog/resolve/main/data.zip",
                          "Where `pc_pretrain.py prepare` downloads DailyDialog from (CC BY-NC-SA 4.0).")
TOPICALCHAT_URL = setting("ALPHA_PC_TOPICALCHAT_URL",
                          "https://raw.githubusercontent.com/alexa/Topical-Chat/master/conversations/train.json",
                          "Where `pc_pretrain.py prepare` downloads Topical-Chat from (CDLA-Sharing-1.0).")
EMPATHETIC_URL = setting("ALPHA_PC_EMPATHETIC_URL",
                         "https://dl.fbaipublicfiles.com/parlai/empatheticdialogues/empatheticdialogues.tar.gz",
                         "Where `pc_pretrain.py prepare` downloads EmpatheticDialogues from (CC BY-NC 4.0).")
BST_URL = setting("ALPHA_PC_BST_URL",
                  "http://parl.ai/downloads/blended_skill_talk/blended_skill_talk.tar.gz",
                  "Where `pc_pretrain.py prepare` downloads BlendedSkillTalk from (research only).")
MAX_DIALOGUES = setting("ALPHA_PC_PRETRAIN_MAX_DIALOGUES", 0,
                        "Most dialogues `prepare` embeds (0 = all).")
MIN_TURNS = setting("ALPHA_PC_PRETRAIN_MIN_TURNS", 3, "Dialogues shorter than this are skipped.")
EMBED_BATCH = setting("ALPHA_PC_PRETRAIN_EMBED_BATCH", 64, "Utterances embedded per batch by `prepare`.")
EVAL_BUDGET_S = setting("ALPHA_PC_PRETRAIN_EVAL_BUDGET_S", 600.0,
                        "Most seconds `eval` spends pretraining its fresh organ.")

DOWNLOAD_DIR = os.path.join(ROOT, "data", "corpora")
_TURN_KEYS = ("turns", "dialog", "dialogue", "utterances", "messages", "content")
_TEXT_KEYS = ("utterance", "text", "message", "value")


def _empathetic(path: str) -> list[list[str]]:
    """EmpatheticDialogues: CSV rows (conv_id, utterance_idx, ..., utterance at
    column 5) with commas escaped as _comma_, in train/valid/test."""
    convs = defaultdict(list)
    with tarfile.open(path) as tz:
        for m in tz.getmembers():
            if not m.name.endswith(".csv"):
                continue
            lines = tz.extractfile(m).read().decode("utf-8", errors="replace").splitlines()
            for line in lines[1:]:
                f = line.split(",")
                if len(f) < 6 or not f[1].isdigit():
                    continue
                convs[(m.name, f[0])].append((int(f[1]), clean(f[5].replace("_comma_", ","))))
    return [[u for _, u in sorted(v)] for v in convs.values()]


def _blended(path: str) -> list[list[str]]:
    """BlendedSkillTalk: two seed utterances, then [speaker, text] pairs."""
    out = []
    with tarfile.open(path) as tz:
        for name in ("train.json", "valid.json", "test.json"):
            try:
                data = json.loads(tz.extractfile(tz.getmember(name)).read())
            except KeyError:
                continue
            for d in data:
                turns = [d.get("free_turker_utterance"), d.get("guided_turker_utterance")]
                turns += [t[1] for t in d.get("dialog", []) if isinstance(t, list) and len(t) == 2]
                turns = [clean(t) for t in turns if isinstance(t, str) and t.strip()]
                if turns:
                    out.append(turns)
    return out


# name -> (url, cached file name, reader)
PRESETS = {
    "dailydialog": (DAILYDIALOG_URL, "dailydialog.zip", None),
    "topicalchat": (TOPICALCHAT_URL, "topicalchat_train.json", None),
    "empatheticdialogues": (EMPATHETIC_URL, "empatheticdialogues.tar.gz", _empathetic),
    "blendedskilltalk": (BST_URL, "blended_skill_talk.tar.gz", _blended),
}


def corpus_path(path: str | None = None) -> str:
    p = path or CORPUS
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


# ---- reading dialogues -----------------------------------------------------------
def clean(text: str) -> str:
    """Undo DailyDialog-style tokenisation ("it ' s" -> "it's", " ," -> ",")."""
    t = re.sub(r"\s+", " ", str(text)).strip()
    t = re.sub(r" ([,.!?;:])", r"\1", t)
    t = re.sub(r" ' ", "'", t)
    t = re.sub(r" (n't|'s|'re|'ve|'ll|'d|'m)\b", r"\1", t)
    return t


def _utterance(x):
    if isinstance(x, str):
        return x
    if isinstance(x, dict):
        for k in _TEXT_KEYS:
            if isinstance(x.get(k), str):
                return x[k]
    return None


def _dialogue(obj):
    if isinstance(obj, dict):
        for k in _TURN_KEYS:
            if isinstance(obj.get(k), list):
                obj = obj[k]
                break
        else:
            return None
    if not isinstance(obj, list):
        return None
    turns = [_utterance(x) for x in obj]
    turns = [clean(t) for t in turns if t and t.strip()]
    return turns or None


def _from_json(data) -> list[list[str]]:
    if isinstance(data, dict):
        if any(isinstance(data.get(k), list) for k in _TURN_KEYS):
            one = _dialogue(data)           # a single dialogue object
            return [one] if one else []
        data = list(data.values())          # a dict of dialogues keyed by id
    if not isinstance(data, list):
        return []
    out = []
    for item in data:
        d = _dialogue(item)
        if d:
            out.append(d)
    return out


def _from_text(text: str) -> list[list[str]]:
    if "__eou__" in text:
        return [[clean(u) for u in line.split("__eou__") if u.strip()]
                for line in text.splitlines() if line.strip()]
    blocks = re.split(r"\n\s*\n", text)
    return [[clean(l) for l in b.splitlines() if l.strip()] for b in blocks if b.strip()]


def _from_bytes(name: str, raw: bytes) -> list[list[str]]:
    low = name.lower()
    if low.endswith(".zip"):
        return _from_zip(raw)
    text = raw.decode("utf-8", errors="replace")
    if low.endswith(".jsonl"):
        out = []
        for line in text.splitlines():
            if line.strip():
                d = _dialogue(json.loads(line))     # one dialogue per line
                if d:
                    out.append(d)
        return out
    if low.endswith(".json"):
        return _from_json(json.loads(text))
    if low.endswith(".txt"):
        return _from_text(text)
    return []


def _from_zip(raw: bytes) -> list[list[str]]:
    out = []
    with zipfile.ZipFile(io.BytesIO(raw)) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        # ConvLab's unified format ships the full set as dialogues.json
        preferred = [n for n in names if os.path.basename(n) == "dialogues.json"]
        for n in preferred or names:
            if os.path.basename(n).startswith(("dummy", "ontology", "README")):
                continue
            try:
                out += _from_bytes(n, z.read(n))
            except Exception as e:
                print(f"  skipped {n}: {type(e).__name__}: {e}")
    return out


def read_dialogues(path: str) -> list[list[str]]:
    """Every dialogue found in a file or directory (recursively)."""
    if os.path.isdir(path):
        out = []
        for base, _, files in os.walk(path):
            for f in sorted(files):
                out += read_dialogues(os.path.join(base, f))
        return out
    with open(path, "rb") as f:
        return _from_bytes(path, f.read())


def download(url: str, dest_dir: str = DOWNLOAD_DIR, name: str | None = None) -> str:
    os.makedirs(dest_dir, exist_ok=True)
    dest = os.path.join(dest_dir, name or os.path.basename(url.split("?")[0]))
    if os.path.exists(dest):
        print(f"using cached {dest}")
        return dest
    print(f"downloading {url}")
    tmp = dest + ".part"
    with urllib.request.urlopen(url, timeout=60) as r, open(tmp, "wb") as f:
        while chunk := r.read(1 << 20):
            f.write(chunk)
    os.replace(tmp, dest)
    print(f"saved {dest} ({os.path.getsize(dest) / 1e6:.1f} MB)")
    return dest


# ---- embedding -------------------------------------------------------------------
def embed_all(texts: list[str], embedder, batch: int = EMBED_BATCH) -> np.ndarray:
    """Embed in batches of similar length (little padding), returned in input order."""
    order = sorted(range(len(texts)), key=lambda i: len(texts[i]))
    vecs = _embed_sorted([texts[i] for i in order], embedder, batch)
    out = np.empty_like(vecs)
    out[order] = vecs
    return out


def _embed_sorted(texts: list[str], embedder, batch: int) -> np.ndarray:
    many = getattr(embedder, "embed_many", None)
    out, t0 = [], time.time()
    for i in range(0, len(texts), batch):
        chunk = texts[i:i + batch]
        out.append(many(chunk) if many else np.stack([embedder.embed(t) for t in chunk]))
        if (i // batch) % 50 == 0:
            done = i + len(chunk)
            rate = done / max(1e-6, time.time() - t0)
            print(f"  embedded {done}/{len(texts)} ({rate:.0f}/s)", flush=True)
    return np.concatenate(out).astype(np.float32)


def build_corpus(dialogues, embedder, source: str) -> dict:
    """Unique utterances embedded once; dialogues as index runs into them."""
    dialogues = [d for d in dialogues if len(d) >= MIN_TURNS]
    if MAX_DIALOGUES:
        dialogues = dialogues[:MAX_DIALOGUES]
    index: dict[str, int] = {}
    seq, offsets = [], [0]
    for d in dialogues:
        for u in d:
            seq.append(index.setdefault(u, len(index)))
        offsets.append(len(seq))
    texts = list(index)
    print(f"{len(dialogues)} dialogues, {len(seq)} turns, {len(texts)} unique utterances")
    E = embed_all(texts, embedder)
    model = getattr(embedder, "model_name", type(embedder).__name__)
    return {"E": E.astype(np.float16), "seq": np.asarray(seq, dtype=np.int32),
            "offsets": np.asarray(offsets, dtype=np.int64),
            "model": np.asarray(str(model)), "source": np.asarray(source),
            "ident": np.asarray(f"{os.path.basename(source)}:{len(dialogues)}:{len(seq)}:{model}")}


def merge_corpora(parts: list[dict]) -> dict:
    """One corpus from several: utterance tables stacked, indices shifted."""
    if len(parts) == 1:
        return parts[0]
    E, seq, offsets, shift, base = [], [], [np.zeros(1, np.int64)], 0, 0
    for c in parts:
        E.append(c["E"])
        seq.append(c["seq"].astype(np.int64) + shift)
        offsets.append(c["offsets"][1:].astype(np.int64) + base)
        shift += len(c["E"])
        base += len(c["seq"])
    models = {str(c["model"]) for c in parts}
    return {"E": np.concatenate(E), "seq": np.concatenate(seq).astype(np.int32),
            "offsets": np.concatenate(offsets).astype(np.int64),
            "model": np.asarray("+".join(sorted(models))),
            "source": np.asarray("+".join(str(c["source"]) for c in parts)),
            "ident": np.asarray("+".join(str(c["ident"]) for c in parts))}


def load_saved(path: str) -> dict:
    with np.load(path, allow_pickle=False) as z:
        return {k: z[k] for k in z.files}


def prepare_one(source: str, embedder) -> dict | None:
    """A named set (downloaded and cached) or a file/dir/URL, embedded."""
    model = getattr(embedder, "model_name", type(embedder).__name__)
    if source in PRESETS:
        url, fname, reader = PRESETS[source]
        cache = os.path.join(DOWNLOAD_DIR, f"{source}.{model}.npz")
        if os.path.exists(cache):
            print(f"{source}: using cached embeddings {cache}")
            return load_saved(cache)
        path = download(url, name=fname)
        dialogues = reader(path) if reader else read_dialogues(path)
        print(f"{source}: ", end="")
        corpus = build_corpus(dialogues, embedder, source)
        save_corpus(corpus, cache)
        return corpus
    path = download(source) if source.startswith(("http://", "https://")) else source
    if not os.path.exists(path):
        print(f"no such file or directory: {path}")
        return None
    dialogues = read_dialogues(path)
    if not dialogues:
        print(f"no dialogues found in {path}")
        return None
    return build_corpus(dialogues, embedder, path)


def save_corpus(corpus: dict, path: str) -> None:
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".tmp.npz"
    np.savez(tmp, **corpus)
    os.replace(tmp, path)


# ---- evaluation --------------------------------------------------------------------
def _fresh(dim: int, corpus: str | None):
    from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory
    return PredictiveCodingMemory(device="cpu", sizes=[2 * dim, 256, 128, dim],
                                  heldout_frac=0.0, corpus_path=corpus)


def _stream_skill(net, users, replies, split=0.8) -> dict:
    """Online-train on the first `split` of a stream (+ one sleep), score the rest."""
    dim = users[0].size
    cues = [np.concatenate([u, r]) for u, r in zip(users[:-1], replies[:-1])]
    targets = users[1:]
    cut = int(round(len(targets) * split))
    for c, t in zip(cues[:cut], targets[:cut]):
        net.learn(c, t)
    net.replay(budget_s=30.0)
    mean = np.mean(targets[:cut], axis=0)
    e_pc = e_copy = e_mean = 0.0
    for c, t in zip(cues[cut:], targets[cut:]):
        e_pc += float(np.linalg.norm(t - net.predict(c)))
        e_copy += float(np.linalg.norm(t - c[:dim]))
        e_mean += float(np.linalg.norm(t - mean))
        net._track_history(c[:dim])
        net._track_topics(t)
    base = min(e_copy, e_mean)
    return {"skill": 1.0 - e_pc / base if base > 1e-12 else None, "n_test": len(targets) - cut}


def evaluate(path: str, budget_s: float = EVAL_BUDGET_S) -> int:
    from Memory_Drive.GraphMemory.embeddings import get_default_embedder
    from ProvingGround import pc_curricula as pcc
    emb = get_default_embedder()
    probe = _fresh(int(np.asarray(emb.embed("hello")).size), path)
    if probe.corpus is None:
        print(f"no usable corpus at {path}; run `prepare` first")
        return 2
    model = getattr(emb, "model_name", type(emb).__name__)
    if probe.corpus["model"] != model:
        print(f"WARNING: corpus embedded with {probe.corpus['model']}, embedder now is {model}")
    dim = probe.out_dim
    C = probe.corpus
    print(f"corpus {C['ident']}: {len(C['train'])} train / {len(C['heldout'])} held-out transitions")

    print("pretraining a fresh organ ...", flush=True)
    t0 = time.time()
    stats = None
    while not probe.pretrain_done and time.time() - t0 < budget_s:
        stats = probe.pretrain(budget_s=min(60.0, budget_s - (time.time() - t0)))
        print(f"  progress {stats['progress']:.0%}  held-out borrowed skill "
              f"{stats['corpus_before']:+.3f} -> {stats['corpus_after']:+.3f}", flush=True)
    fmt = lambda v: "   n/a" if v is None else f"{v:+.3f}"

    rows = []
    for cid, gen in pcc.CURRICULA.items():
        ex = gen(pcc.STREAM_LEN, 0)
        users = [np.asarray(emb.embed(u), dtype=np.float32) for u, _ in ex]
        replies = [np.asarray(emb.embed(r), dtype=np.float32) for _, r in ex]
        plain = _stream_skill(_fresh(dim, None), users, replies)
        pre = _fresh(dim, path)
        _copy_weights(probe, pre)
        rows.append((cid, plain["skill"], _stream_skill(pre, users, replies)["skill"]))
    try:
        from Core.paths import state_dir
        from tools.pc_eval import history_texts
        texts, _ = history_texts(state_dir())
        if len(texts) >= 10:
            users = [np.asarray(emb.embed(t), dtype=np.float32) for t in texts]
            zeros = [np.zeros_like(u) for u in users]       # replies are not in telemetry
            plain = _stream_skill(_fresh(dim, None), users, zeros)
            pre = _fresh(dim, path)
            _copy_weights(probe, pre)
            rows.append((f"your history ({len(texts)})", plain["skill"],
                         _stream_skill(pre, users, zeros)["skill"]))
    except Exception as e:
        print(f"(live history skipped: {e})")

    print(f"\n{'data':<26}{'no pretrain':>12}{'pretrained':>12}")
    print(f"{'held-out borrowed':<26}{fmt(probe._worst(_fresh(dim, path).corpus_skill())):>12}"
          f"{fmt(probe._worst(probe.corpus_skill())):>12}")
    for name, a, b in rows:
        print(f"{name:<26}{fmt(a):>12}{fmt(b):>12}")
    print("\nskill = 1 - error / best trivial guess (copy-last or mean), held-out turns only.")
    return 0


def _copy_weights(src, dst) -> None:
    """Start `dst` from `src`'s pretrained state (weights, scaling, anchor)."""
    dst.W = [None] + [w.clone() for w in src.W[1:]]
    dst.b = [None] + [b.clone() for b in src.b[1:]]
    for k in ("_in_mu", "_in_var", "ema_target", "_a_num", "_a_den", "_pre_steps", "_pre_complete"):
        v = getattr(src, k)
        setattr(dst, k, v.copy() if isinstance(v, np.ndarray) else v)


# ---- CLI ------------------------------------------------------------------------------
def main(argv=None) -> int:
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("prepare", help="read + embed dialogues into the corpus file")
    p.add_argument("--source", action="append", default=None,
                   help="'recommended' (default), a set name (" + ", ".join(PRESETS)
                        + ") or a dialogue file/dir/URL; repeatable")
    p.add_argument("--out", default=None, help=f"corpus file (default {CORPUS})")
    e = sub.add_parser("eval", help="fresh organs with vs without pretraining")
    e.add_argument("--corpus", default=None)
    e.add_argument("--budget", type=float, default=EVAL_BUDGET_S)
    args = ap.parse_args(argv)
    if args.cmd == "eval":
        return evaluate(corpus_path(args.corpus), args.budget)

    sources = []
    for src in args.source or ["recommended"]:
        sources += list(PRESETS) if src == "recommended" else [src]
    from Memory_Drive.GraphMemory.embeddings import get_default_embedder
    emb = get_default_embedder()
    parts = [c for c in (prepare_one(src, emb) for src in sources) if c is not None]
    if not parts:
        return 2
    corpus = merge_corpora(parts)
    out = corpus_path(args.out)
    save_corpus(corpus, out)
    n_dlg = len(corpus["offsets"]) - 1
    print(f"wrote {out} ({os.path.getsize(out) / 1e6:.1f} MB, {n_dlg} dialogues, "
          f"{len(corpus['seq'])} turns from {', '.join(sources)}): Alpha pretrains on it while asleep")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
