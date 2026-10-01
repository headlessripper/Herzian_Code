"""Phase 7.6b: dialogue corpora -> embedded corpus file -> organ pretraining
and rehearsal. A hashing-free fake embedder keeps it fast and offline."""
import io
import json
import os
import zipfile

import numpy as np
import pytest

torch = pytest.importorskip("torch")
from tools import pc_pretrain as pp
from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory

DIM = 32


class FakeEmbedder:
    """One fixed direction per topic word (+ small noise per sentence)."""
    model_name = "fake"

    def embed(self, text):
        key = next((w for w in ("cook", "trip", "song", "work") if w in text), text)
        base = np.random.default_rng(sum(map(ord, key))).standard_normal(DIM)
        noise = np.random.default_rng(sum(map(ord, text)) + 7).standard_normal(DIM) * 0.05
        v = base + noise
        return (v / np.linalg.norm(v)).astype(np.float32)


def _planted(n=200, seed=0):
    """Dialogues whose topic cycles cook -> trip -> song -> work."""
    rng = np.random.default_rng(seed)
    words = ["cook", "trip", "song", "work"]
    out = []
    for _ in range(n):
        s = int(rng.integers(4))
        out.append([f"about {words[(s + i) % 4]} {int(rng.integers(50))}" for i in range(8)])
    return out


def test_readers_handle_the_common_formats(tmp_path):
    assert pp.clean("it ' s fine , isn ' t it ?") == "it's fine, isn't it?"
    dd = tmp_path / "dialogues_text.txt"
    dd.write_text("Hi . __eou__ Hello ! __eou__ How are you ? __eou__\nA __eou__ B __eou__\n")
    assert pp.read_dialogues(str(dd)) == [["Hi.", "Hello!", "How are you?"], ["A", "B"]]
    convlab = [{"dialogue_id": "x", "turns": [{"speaker": "user", "utterance": "one"},
                                              {"speaker": "system", "utterance": "two"}]}]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("data/dialogues.json", json.dumps(convlab))
        z.writestr("data/dummy_data.json", json.dumps(convlab * 3))
    zp = tmp_path / "data.zip"
    zp.write_bytes(buf.getvalue())
    assert pp.read_dialogues(str(zp)) == [["one", "two"]]
    jl = tmp_path / "d.jsonl"
    jl.write_text('["a","b","c"]\n{"messages": [{"text": "x"}, {"text": "y"}]}\n')
    assert pp.read_dialogues(str(jl)) == [["a", "b", "c"], ["x", "y"]]
    topical = {"t1": {"content": [{"message": "m1"}, {"message": "m2"}]}}
    tj = tmp_path / "topical.json"
    tj.write_text(json.dumps(topical))
    assert pp.read_dialogues(str(tj)) == [["m1", "m2"]]
    blank = tmp_path / "plain.txt"
    blank.write_text("a\nb\n\nc\nd\ne\n")
    assert pp.read_dialogues(str(blank)) == [["a", "b"], ["c", "d", "e"]]


def _corpus(tmp_path, n=200):
    c = pp.build_corpus(_planted(n), FakeEmbedder(), "planted")
    path = str(tmp_path / "corpus.npz")
    pp.save_corpus(c, path)
    return path


def _organ(**kw):
    kw.setdefault("device", "cpu")
    kw.setdefault("sizes", [2 * DIM, 64, 32, DIM])
    return PredictiveCodingMemory(**kw)


def test_corpus_dedupes_and_loads_both_roles(tmp_path):
    path = _corpus(tmp_path, n=10)
    with np.load(path) as z:
        assert z["E"].shape[1] == DIM and len(z["offsets"]) == 11
        assert z["E"].shape[0] < len(z["seq"])                 # repeats embedded once
    pc = _organ(corpus_path=path)
    C = pc.corpus
    # 8 turns -> 3 transitions per role, 2 roles, 10 dialogues
    assert len(C["u"]) == 60
    assert pc._corpus_x(C["train"][:5]).shape == (5, pc.in_dim)


def test_wrong_width_corpus_is_ignored(tmp_path):
    path = _corpus(tmp_path, n=5)
    pc = _organ(sizes=[2 * 16, 64, 32, 16], corpus_path=path)
    assert pc.corpus is None and pc.pretrain_done


def test_pretraining_learns_the_borrowed_structure_and_resumes(tmp_path):
    path = _corpus(tmp_path)
    pc = _organ(corpus_path=path)
    first = pc.pretrain(budget_s=0.0)                        # one chunk of one step
    assert first["steps"] == 1 and not first["done"]
    while not pc.pretrain_done:
        last = pc.pretrain(budget_s=60.0)
    assert last["done"] and last["progress"] == 1.0
    assert pc._worst(pc.corpus_skill()) > 0.3                # beats copy-last AND the mean
    assert pc.pretrain()["steps"] == 0                       # nothing left to do


def test_progress_survives_a_restart_and_a_new_corpus_restarts(tmp_path):
    path = _corpus(tmp_path)
    p = str(tmp_path / "pc.pt")
    pc = _organ(path=p, corpus_path=path)
    pc.pretrain(budget_s=0.0)
    pc.save()
    again = _organ(path=p, corpus_path=path)
    assert again._pre_steps == 1
    other = pp.build_corpus(_planted(50, seed=1), FakeEmbedder(), "other")
    pp.save_corpus(other, str(tmp_path / "other.npz"))
    fresh = _organ(path=p, corpus_path=str(tmp_path / "other.npz"))
    assert fresh._pre_steps == 0


def test_replay_rehearses_borrowed_dialogue_less_as_own_history_grows(tmp_path):
    path = _corpus(tmp_path)
    pc = _organ(corpus_path=path, heldout_frac=0.0)
    emb = FakeEmbedder()
    share0 = pc.borrowed_share()
    for d in _planted(20, seed=3):
        for a, b, c in zip(d, d[1:], d[2:]):
            pc.learn(np.concatenate([emb.embed(a), emb.embed(b)]), emb.embed(c))
    assert pc.borrowed_share() < share0
    stats = pc.replay(epochs=1, budget_s=10)
    assert stats["borrowed_per_step"] > 0 and stats["steps"] > 0


def test_no_corpus_means_no_rehearsal():
    pc = _organ()
    assert pc.borrowed_share() == 0.0 and pc.pretrain_done
    assert pc.pretrain()["steps"] == 0


def _tar(path, files):
    import tarfile
    with tarfile.open(path, "w:gz") as tz:
        for name, text in files.items():
            data = text.encode("utf-8")
            info = tarfile.TarInfo(name)
            info.size = len(data)
            tz.addfile(info, io.BytesIO(data))


def test_named_set_readers(tmp_path):
    ed = tmp_path / "ed.tar.gz"
    _tar(str(ed), {"empatheticdialogues/train.csv":
                   "conv_id,utterance_idx,context,prompt,speaker_idx,utterance,selfeval,tags\n"
                   "c1,2,sad,p,1,Oh no_comma_ why?,5|5,\n"
                   "c1,1,sad,p,0,I lost my keys.,5|5,\n"
                   "c2,1,joy,p,0,Great news!,,\n"})
    assert sorted(pp._empathetic(str(ed))) == [["Great news!"], ["I lost my keys.", "Oh no, why?"]]
    bst = tmp_path / "bst.tar.gz"
    _tar(str(bst), {"train.json": json.dumps([{"free_turker_utterance": "a",
                                                "guided_turker_utterance": "b",
                                                "dialog": [[0, "c"], [1, "d"]]}])})
    assert pp._blended(str(bst)) == [["a", "b", "c", "d"]]


def test_merged_corpus_keeps_every_dialogue_intact(tmp_path):
    emb = FakeEmbedder()
    a = pp.build_corpus([["about cook 1", "about trip 2", "about song 3"]], emb, "a")
    b = pp.build_corpus([["about work 4", "about cook 5", "about trip 6", "about song 7"]], emb, "b")
    m = pp.merge_corpora([a, b])
    assert list(m["offsets"]) == [0, 3, 7]
    turns = [m["E"][i] for i in m["seq"][3:7]]
    assert np.allclose(turns[0], emb.embed("about work 4"), atol=1e-3)
    assert str(m["ident"]).count("+") == 1


def test_on_demand_history_matches_what_learn_builds(tmp_path):
    emb = FakeEmbedder()
    dlg = [f"about {w} {i}" for i, w in enumerate(["cook", "trip", "song", "work"] * 3)]
    path = str(tmp_path / "one.npz")
    pp.save_corpus(pp.build_corpus([dlg], emb, "one"), path)
    pc = _organ(corpus_path=path)
    C = pc.corpus
    chain = [i for i in range(len(C["u"])) if C["prev"][i] >= 0 or C["first"][i]][:5]
    online = PredictiveCodingMemory(device="cpu", sizes=[2 * DIM, 64, 32, DIM])
    for i in chain:                       # role-0 chain: rows 0..4 in order
        want = online._hist if online._hist is not None else np.zeros(DIM, np.float32)
        assert np.allclose(pc._corpus_hist(np.array([i]))[0], want, atol=2e-3)
        online._track_history(C["E"][C["u"][i]].astype(np.float32))


def test_a_finished_corpus_loads_only_a_rehearsal_sample(tmp_path, monkeypatch):
    import Memory_Drive.Plasticity.predictive_coding as pcm
    path = _corpus(tmp_path)
    p = str(tmp_path / "pc.pt")
    pc = _organ(path=p, corpus_path=path)
    full = len(pc.corpus["u"])
    while not pc.pretrain_done:
        pc.pretrain(budget_s=60.0)
    pc.save()
    monkeypatch.setattr(pcm, "REHEARSE_MAX", full // 4)
    again = _organ(path=p, corpus_path=path)
    assert again.pretrain_done and len(again.corpus["u"]) <= full // 4 + 6
    assert again.borrowed_share() > 0                     # still rehearsed in replay
