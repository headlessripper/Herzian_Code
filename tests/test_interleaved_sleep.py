import random
import time

from Memory_Drive.Episodic.episodic import EpisodicMemory
from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.GraphMemory.embeddings import HashingEmbedder


def test_older_samples_by_importance_and_skips_the_recent(tmp_path):
    mem = GraphMemory(str(tmp_path / "g.sqlite"), embedder=HashingEmbedder())
    for i in range(20):
        mem.remember(f"moment {i}")
    obs = mem.storage.all_observations()
    for _ in range(30):
        mem.storage.touch_observations([obs[2].id], now=time.time())            # an old, much-recalled memory
    epi = EpisodicMemory(mem)
    picks = [e.text for e in epi.older(k=3, skip_recent=5, rng=random.Random(0))]
    assert len(picks) == 3 and not any(t in picks for t in [f"moment {i}" for i in range(15, 20)])
    counts = {}
    for seed in range(40):
        for e in epi.older(k=3, skip_recent=5, rng=random.Random(seed)):
            counts[e.text] = counts.get(e.text, 0) + 1
    assert counts.get("moment 2", 0) == max(counts.values())
    assert [e.text for e in epi.older(3, 5, random.Random(1))] == [e.text for e in epi.older(3, 5, random.Random(1))]
    mem.close()


def test_predictor_replay_mixes_in_old_experience():
    import numpy as np
    from Memory_Drive.Plasticity import predictive_coding as pcm
    m = pcm.PredictiveCodingMemory(sizes=[8, 8, 8], delta=False, center=False, heldout_frac=0.0, device="cpu")
    rng = np.random.default_rng(0)
    for i in range(40):
        m.learn(rng.normal(size=8).astype("float32"), rng.normal(size=8).astype("float32"))
    seen = []
    orig = m.learn_batch
    m.learn_batch = lambda cues, tgts, eta=None: (seen.append(len(cues)), orig(cues, tgts, eta))[1]
    m.replay(epochs=1, batch=10)
    assert seen and m.last_replay_old > 0
