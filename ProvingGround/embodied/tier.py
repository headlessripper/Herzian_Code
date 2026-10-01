"""The `grid` tier (Phase 9b): every MiniGrid environment x contestant for many
seeded episodes (the same layouts for everyone), scored on beating a random
walker on those layouts and on improving from the first episodes to the last."""
from __future__ import annotations

import logging

from Core.config import setting

from .contestants import (GridChatContestant, GridMindContestant, MapOrganContestant, PredictiveOrganContestant,
                          RandomWalker, RawOrganContestant, play_episode)
from .grid import ENVS, GridEnv

EPISODES = setting("ALPHA_GRID_EPISODES", 20, "Episodes per environment for the organ contestants.")
CHAT_EPISODES = setting("ALPHA_GRID_CHAT_EPISODES", 10,
                        "Episodes per environment for the chat contestants (one cortex call per step).")
IMPROVE_MARGIN = setting("ALPHA_GRID_IMPROVE_MARGIN", 0.05,
                         "Last-5 minus first-5 mean reward that counts as improving.")
CEILING = setting("ALPHA_GRID_CEILING", 0.9, "Last-5 success rate that counts as already at ceiling.")
MATCH_MARGIN = setting("ALPHA_GRID_MATCH_MARGIN", 0.05,
                       "How close to the map organs' mean reward counts as matching them.")

GRID_CONFIGS = ["map_organs", "predictive_organs", "raw_organs", "random", "bare_llm", "full"]
CHAT_CONFIGS = ("bare_llm", "full")
CHECKS = ["beats_random", "improves"]
WINDOW = 5

log = logging.getLogger("alpha.grid")


def _mean(xs) -> float:
    return sum(xs) / len(xs) if xs else 0.0


def n_episodes(cfg: str, episodes: int | None = None) -> int:
    return episodes or (CHAT_EPISODES if cfg in CHAT_CONFIGS else EPISODES)


def metrics(eps: list[dict]) -> dict:
    k = min(WINDOW, len(eps))
    rewards = [float(e["reward"]) for e in eps]
    solved = [1.0 if e["solved"] else 0.0 for e in eps]
    first, last = _mean(rewards[:k]), _mean(rewards[-k:]) if k else 0.0
    return {"episodes": len(eps), "success_rate": _mean(solved), "mean_reward": _mean(rewards),
            "first5": first, "last5": last, "slope": last - first,
            "last5_success": _mean(solved[-k:]) if k else 0.0,
            "total_steps": sum(int(e["steps"]) for e in eps), "rewards": rewards}


def checks_for(m: dict, floor: float) -> list[tuple[str, bool, float]]:
    return [("beats_random", m["mean_reward"] > floor, m["mean_reward"]),
            ("improves", m["slope"] >= IMPROVE_MARGIN or m["last5_success"] >= CEILING, m["slope"])]


def matched_at(rewards: list[float], reference: list[float], margin: float = MATCH_MARGIN,
               window: int = 3) -> int | None:
    """The first episode (1-based) from which a rolling `window` mean reward is
    within `margin` of the reference's mean on the same layouts; None if never."""
    if not reference:
        return None
    target = _mean(reference[:len(rewards)])
    for i in range(window - 1, len(rewards)):
        if _mean(rewards[i - window + 1:i + 1]) >= target - margin:
            return i - window + 2
    return None


def default_factory(cfg: str, seed: int):
    from ProvingGround.cognition.contestants import load_temperament
    if cfg == "map_organs":
        return MapOrganContestant(load_temperament(seed), seed)
    if cfg == "predictive_organs":
        return PredictiveOrganContestant(load_temperament(seed), seed)
    if cfg == "predictive_frozen":              # ablation: the forward model's network never learns
        return PredictiveOrganContestant(load_temperament(seed), seed, plastic=False)
    if cfg == "predictive_fused":               # control: the 9b-D encoding, one label per kind of thing
        return PredictiveOrganContestant(load_temperament(seed), seed, features=False)
    if cfg == "raw_organs":
        return RawOrganContestant(load_temperament(seed), seed)
    if cfg == "random":
        return RandomWalker(seed)
    if cfg == "bare_llm":
        from Core import Alpha
        return GridChatContestant(Alpha.get_local_llm(), seed)
    if cfg == "full":
        return GridMindContestant(load_temperament(seed), seed)
    raise ValueError(f"unknown grid contestant {cfg!r}")


def _play(env_name: str, contestant, episodes: int, seed: int, watch: bool = False) -> list[dict]:
    env = GridEnv(ENVS[env_name], seed, watch=watch)
    env.caption = f"{getattr(contestant, 'name', 'contestant')} | {env_name}"
    try:
        return [play_episode(env, contestant, k) for k in range(episodes)]
    finally:
        env.close()


def _model_id(configs) -> str:
    if not any(c in CHAT_CONFIGS for c in configs):
        return "organs-only"
    from ..configs import cortex_model_id
    return cortex_model_id()


def _play_one(store, run_id, factory, env_name, cfg, seed, episodes, floor_rewards, watch,
              reference=None) -> tuple[dict, dict | None]:
    """One environment x contestant into the store, and its metrics. Never raises."""
    counts = {"pass": 0, "fail": 0, "error": 0, "skip": 0}
    n = n_episodes(cfg, episodes)
    m = None
    try:
        contestant = factory(cfg, seed)
        try:
            eps = _play(env_name, contestant, n, seed, watch)
            accuracy = getattr(contestant, "episode_accuracy", None)
        finally:
            contestant.close()
        m = {**metrics(eps), "invalid": getattr(contestant, "invalid", 0), "accuracy": accuracy}
        if cfg == "predictive_organs":
            m["matched_a_at"] = matched_at(m["rewards"], reference)
        if cfg == "random":
            store.add_result(run_id, env_name, "floor", cfg, 0, "skip", m["mean_reward"], 0.0, {"detail": m})
            counts["skip"] += 1
            return counts, m
        floor = _mean(floor_rewards[:n])
        for name, ok, val in checks_for(m, floor):
            outcome = "pass" if ok else "fail"
            counts[outcome] += 1
            store.add_result(run_id, env_name, name, cfg, 0, outcome, val, 0.0,
                             {"detail": {**m, "random_mean": floor}})
    except Exception as e:
        log.exception("grid %s/%s failed", env_name, cfg)
        for name in (["floor"] if cfg == "random" else CHECKS):
            counts["error"] += 1
            store.add_result(run_id, env_name, name, cfg, 0, "error", None, 0.0,
                             {"detail": f"{type(e).__name__}: {e}"})
        m = None
    return counts, m


def run_grid_tier(store, *, configs=None, envs=None, seed: int = 0, episodes: int | None = None,
                  progress=None, notes: str = "", contestant_factory=None, model_id_fn=None,
                  watch: bool = False) -> int:
    configs, envs = list(configs or GRID_CONFIGS), list(envs or ENVS)
    bad = [e for e in envs if e not in ENVS]
    if bad:
        raise ValueError(f"unknown grid environments {bad}; known: {sorted(ENVS)}")
    factory = contestant_factory or default_factory
    run_id = store.start_run("grid", 1, configs, notes=notes)
    longest = max(n_episodes(c, episodes) for c in configs)
    jobs = [(e, c) for e in envs for c in configs]
    floors: dict[str, list[float]] = {}
    reference: dict[str, list[float]] = {}          # the map organs' rewards: the bar for C
    for done, (env_name, cfg) in enumerate(jobs, 1):
        if env_name not in floors:      # the random walker on the same layouts: the floor
            floors[env_name] = [e["reward"] for e in _play(env_name, RandomWalker(seed), longest, seed)]
        counts, m = _play_one(store, run_id, factory, env_name, cfg, seed, episodes, floors[env_name], watch,
                              reference.get(env_name))
        if cfg == "map_organs" and m:
            reference[env_name] = m["rewards"]
        if progress:
            progress({"event": "done", "scenario": env_name, "config": cfg, "trial": 0,
                      "done": done, "total": len(jobs), "run_id": run_id, **counts})
    try:
        store.set_model(run_id, (model_id_fn or (lambda: _model_id(configs)))())
    except Exception:
        pass
    store.finish_run(run_id)
    return run_id
