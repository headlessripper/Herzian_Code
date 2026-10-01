"""Phase 7.5 C4: predictive curricula, conversations with PLANTED, learnable
structure, for proving the predictive organ learns more than "the next turn
looks like the last one".

Template-generated and embeddings-only (no cortex), so the `pc` tier runs in
seconds. Each curriculum is a stream of exchanges (user line, Alpha's reply);
an organ is trained on the first 80% (online, then one sleep replay when it
has one) and scored on the last 20%, which it never trained on:

  pc_cross_topic   cooking -> travel -> music -> cooking ... (a topic cycle
                   copy-last always gets wrong)
  pc_ritual        greeting -> question -> thanks, repeated
  pc_follow_reply  the next user turn picks up the topic of ALPHA'S REPLY,
                   which is random: learnable only from a reply-aware cue
  pc_shuffled      the cross-topic turns in random order: the control, where
                   nothing beats the average turn

Configs compared: pc_v1 (the 7.2 dynamics), pc_v2_user (v2, user-only cue),
pc_v2 (v2, reply-aware cue + sleep replay: what Alpha runs).
"""
from __future__ import annotations

import random

import numpy as np

from Core.config import setting

STREAM_LEN = setting("ALPHA_PG_PC_EXCHANGES", 150, "Exchanges generated per predictive curriculum.")
TRAIN_SPLIT = setting("ALPHA_PG_PC_TRAIN_SPLIT", 0.8, "Share of a curriculum trained on (the rest is scored).")
SLEEP_BUDGET_S = setting("ALPHA_PG_PC_SLEEP_BUDGET_S", 30.0, "Replay time allowed per curriculum.")
PASS_SKILL_COPY = setting("ALPHA_PG_PC_PASS_SKILL_COPY", 0.1,
                          "Skill over copy-last a structured curriculum must exceed.")
CONTROL_MAX_SKILL = setting("ALPHA_PG_PC_CONTROL_MAX_SKILL", 0.05,
                            "The shuffled control must stay below this skill over the average turn.")

TOPICS = {
    "cooking": ["I tried a new {} recipe tonight.", "What goes well with {} for dinner?",
                "My {} stew came out too salty.", "Any tips for cooking {}?"],
    "travel": ["I'm planning a trip to {} next month.", "Have you heard good things about {}?",
               "The flight to {} was delayed again.", "What should I pack for {}?"],
    "music": ["I've been listening to a lot of {} lately.", "Can you recommend some {}?",
              "I went to a {} concert last night.", "Learning to play {} is hard."],
    "work": ["My {} deadline moved up again.", "The {} meeting ran long today.",
             "I'm stuck on the {} report.", "My manager liked the {} plan."],
}
FILL = {
    "cooking": ["lentil", "tofu", "jollof", "pasta", "egusi", "curry"],
    "travel": ["Lisbon", "Nairobi", "Kyoto", "Accra", "Lima", "Oslo"],
    "music": ["highlife", "jazz", "afrobeat", "piano", "cello", "blues"],
    "work": ["budget", "quarterly", "hiring", "design", "audit", "launch"],
}
RITUAL = [["Good morning!", "Morning! Hope you slept well.", "Hi there, good morning."],
          ["How does the weather look today?", "Is it going to rain later?", "What's today's forecast?"],
          ["Thanks, talk soon.", "Great, thank you. Bye for now.", "Cheers, catch you later."]]
REPLY = {t: [f"Speaking of {t}, that reminds me of something.",
             f"I find {t} genuinely interesting.", f"Let's talk about {t} for a moment."]
         for t in TOPICS}
ORDER = ["cooking", "travel", "music"]


def _line(rng, topic):
    return rng.choice(TOPICS[topic]).format(rng.choice(FILL[topic]))


def cross_topic(n, seed=0):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        t = ORDER[i % len(ORDER)]
        out.append((_line(rng, t), rng.choice(REPLY[rng.choice(list(TOPICS))])))
    return out


def ritual(n, seed=0):
    rng = random.Random(seed)
    return [(rng.choice(RITUAL[i % 3]), "Of course.") for i in range(n)]


def follow_reply(n, seed=0):
    rng = random.Random(seed)
    out, nxt = [], rng.choice(list(TOPICS))
    for _ in range(n):
        reply_topic = rng.choice(list(TOPICS))
        out.append((_line(rng, nxt), rng.choice(REPLY[reply_topic])))
        nxt = reply_topic              # the user follows Alpha's lead
    return out


def shuffled(n, seed=0):
    ex = cross_topic(n, seed)
    random.Random(seed + 1).shuffle(ex)
    return ex


def history(n, seed=0):
    """cooking -> travel -> cooking -> music -> cooking -> travel ...: what
    follows cooking depends on the turn BEFORE it, so neither this turn nor
    Alpha's (random) reply says which comes next. Learnable only with history."""
    rng = random.Random(seed)
    pattern = ["cooking", "travel", "cooking", "music"]
    return [(_line(rng, pattern[i % 4]), rng.choice(REPLY[rng.choice(list(TOPICS))]))
            for i in range(n)]


def combo(n, seed=0):
    """The next topic is (user topic + reply topic) mod 4: it depends on the
    two TOGETHER, not on either alone, so no map that adds a user term to a
    reply term can get it (an XOR-like task): it needs a nonlinear organ."""
    rng = random.Random(seed)
    names = list(TOPICS)
    out, u = [], rng.randrange(4)
    for _ in range(n):
        r = rng.randrange(4)
        out.append((_line(rng, names[u]), rng.choice(REPLY[names[r]])))
        u = (u + r) % 4
    return out


CURRICULA = {
    "pc_cross_topic": cross_topic,
    "pc_ritual": ritual,
    "pc_follow_reply": follow_reply,
    "pc_history": history,
    "pc_combo": combo,
    "pc_shuffled": shuffled,
}
CONTROLS = {"pc_shuffled"}
PC_CONFIGS = ["pc_v1", "pc_v2_user", "pc_v2", "pc_v3"]
REPLY_AWARE = {"pc_v2", "pc_v3"}


def make_net(config: str, dim: int):
    from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory, V2_PROFILE
    if config == "pc_v1":
        return PredictiveCodingMemory(device="cpu", sizes=[dim, 256, 128, dim],
                                      **{**V2_PROFILE, "eta": 0.2, "delta": False,
                                         "center": False, "heldout_frac": 0.0})
    if config == "pc_v2_user":
        return PredictiveCodingMemory(device="cpu", sizes=[dim, 256, 128, dim],
                                      **{**V2_PROFILE, "heldout_frac": 0.0})
    if config == "pc_v2":
        return PredictiveCodingMemory(device="cpu", sizes=[2 * dim, 256, 128, dim],
                                      **{**V2_PROFILE, "heldout_frac": 0.0})
    if config == "pc_v3":
        return PredictiveCodingMemory(device="cpu", sizes=[2 * dim, 256, 128, dim],
                                      heldout_frac=0.0)
    raise ValueError(config)


def evaluate_stream(user_vecs, reply_vecs, config: str, split: float = TRAIN_SPLIT,
                    sleep_budget_s: float = SLEEP_BUDGET_S) -> dict:
    """Train `config`'s organ on the first `split` of the stream, score the rest.
    Skills vs copy-last and vs the training mean (1 - err/base; > 0 beats it)."""
    dim = len(user_vecs[0])
    reply_aware = config in REPLY_AWARE
    cues = [np.concatenate([u, r]) if reply_aware else u
            for u, r in zip(user_vecs[:-1], reply_vecs[:-1])]
    targets = list(user_vecs[1:])
    cut = int(round(len(targets) * split))
    net = make_net(config, dim)
    for c, t in zip(cues[:cut], targets[:cut]):
        net.learn(c, t)
    if config != "pc_v1":
        net.replay(budget_s=sleep_budget_s)
    mean = np.mean(targets[:cut], axis=0)
    e_pc = e_copy = e_mean = 0.0
    for c, t in zip(cues[cut:], targets[cut:]):
        e_pc += float(np.linalg.norm(t - net.predict(c)))
        e_copy += float(np.linalg.norm(t - c[:dim]))
        e_mean += float(np.linalg.norm(t - mean))
    sk = lambda base: (1.0 - e_pc / base) if base > 1e-12 else None
    return {"skill_copy": sk(e_copy), "skill_mean": sk(e_mean),
            "n_train": cut, "n_test": len(targets) - cut}


def checks_for(curriculum: str, r: dict) -> list[tuple[str, bool, float | None]]:
    """(check name, passed, value). Structured curricula must beat both
    baselines; the control must NOT beat the average turn."""
    sc, sm = r["skill_copy"], r["skill_mean"]
    if curriculum in CONTROLS:
        return [(f"metric:skill_mean < {CONTROL_MAX_SKILL}",
                 sm is not None and sm < CONTROL_MAX_SKILL, sm)]
    return [(f"metric:skill_copy > {PASS_SKILL_COPY}", sc is not None and sc > PASS_SKILL_COPY, sc),
            ("metric:skill_mean > 0", sm is not None and sm > 0.0, sm)]


def run_pc_tier(store, embed, *, n: int = STREAM_LEN, seed: int = 0, configs=None,
                progress=None, notes: str = "", model_id: str = "embeddings-only") -> int:
    """The `pc` tier: every curriculum x organ config, results into the store."""
    configs = configs or PC_CONFIGS
    run_id = store.start_run("pc", 1, configs, model_id=model_id, notes=notes)
    total, done = len(CURRICULA) * len(configs), 0
    for cid, gen in CURRICULA.items():
        ex = gen(n, seed)
        users = [np.asarray(embed(u), dtype=np.float32) for u, _ in ex]
        replies = [np.asarray(embed(r), dtype=np.float32) for _, r in ex]
        for cfg in configs:
            try:
                r = evaluate_stream(users, replies, cfg)
                for name, ok, val in checks_for(cid, r):
                    store.add_result(run_id, cid, name, cfg, 0, "pass" if ok else "fail",
                                     val, 0.0, {"detail": r})
            except Exception as e:
                store.add_result(run_id, cid, f"metric:skill_copy > {PASS_SKILL_COPY}", cfg, 0, "error",
                                 None, 0.0, {"detail": f"{type(e).__name__}: {e}"})
            done += 1
            if progress:
                progress({"event": "done", "scenario": cid, "config": cfg, "trial": 0,
                          "done": done, "total": total, "run_id": run_id,
                          "pass": 0, "fail": 0, "error": 0, "skip": 0})
    store.finish_run(run_id)
    return run_id
