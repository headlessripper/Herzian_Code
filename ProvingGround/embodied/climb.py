"""The climbing curriculum (Phase 9b-D): 17 rungs of MiniGrid worlds and
generated mazes, each with its own seeded physics after the first. One
contestant climbs them all, so what it learned carries up; it is promoted when
it solves enough of its recent episodes and stops when it plateaus."""
from __future__ import annotations

import logging
import random

from Core.config import setting

from .contestants import play_episode
from .grid import GridEnv
from .physics import RuleSet

MIN_EPISODES = setting("ALPHA_CLIMB_MIN_EPISODES", 5, "Fewest episodes on a rung before promotion.")
WINDOW = setting("ALPHA_CLIMB_WINDOW", 5, "Recent episodes promotion looks at.")
PASS = setting("ALPHA_CLIMB_PASS", 4, "Solved episodes in the window that earn promotion.")
MAX_EPISODES = setting("ALPHA_CLIMB_MAX_EPISODES", 30, "Episodes on one rung without promotion that end the climb.")

LADDER = [("empty", "MiniGrid-Empty-Random-6x6-v0"), ("doorkey5", "MiniGrid-DoorKey-5x5-v0"),
          ("tworooms", "MiniGrid-MultiRoom-N2-S4-v0"), ("doorkey6", "MiniGrid-DoorKey-6x6-v0"),
          ("crossing1", "MiniGrid-SimpleCrossingS9N1-v0"), ("crossing3", "MiniGrid-SimpleCrossingS9N3-v0"),
          ("doorkey8", "MiniGrid-DoorKey-8x8-v0"), ("lava", "MiniGrid-LavaCrossingS9N1-v0"),
          ("fourchain", "MiniGrid-MultiRoom-N4-S5-v1"), ("fourrooms", "MiniGrid-FourRooms-v0"),
          ("maze9", "AlphaMaze-9-v0"), ("maze13", "AlphaMaze-13-v0"),
          ("crossing5", "MiniGrid-SimpleCrossingS11N5-v0"), ("maze17", "AlphaMaze-17-v0"),
          ("maze21key", "AlphaMaze-21-KeyDoor-v0"), ("doorkey16", "MiniGrid-DoorKey-16x16-v0"),
          ("sixchain", "MiniGrid-MultiRoom-N6-v0")]
CLIMB_CONFIGS = ["map_organs", "predictive_organs"]

log = logging.getLogger("alpha.climb")


def rules_for(rung: int, seed: int) -> RuleSet:
    """Rung 1 is normal physics, so there is a baseline to learn; every later
    rung draws its own, fixed for that rung."""
    return RuleSet.normal() if rung == 1 else RuleSet.draw(random.Random(seed * 100 + rung))


def climb(contestant, seed: int = 0, watch: bool = False, progress=None) -> list[dict]:
    rungs = []
    for r, (name, env_id) in enumerate(LADDER, 1):
        rules = rules_for(r, seed)
        env = GridEnv(env_id, seed * 100 + r, watch=watch, rules=rules)
        env.caption = (f"{getattr(contestant, 'name', 'contestant')} | rung {r}/{len(LADDER)} {name} | "
                       f"{rules.describe()}")
        eps, promoted = [], False
        try:
            while len(eps) < MAX_EPISODES:
                eps.append(play_episode(env, contestant, len(eps)))
                if len(eps) >= MIN_EPISODES and sum(e["solved"] for e in eps[-WINDOW:]) >= PASS:
                    promoted = True
                    break
        finally:
            env.close()
        acc = getattr(contestant, "episode_accuracy", None)
        rec = {"rung": r, "name": name, "env": env_id, "rules": rules.describe(), "episodes": len(eps),
               "solved": sum(e["solved"] for e in eps), "rewards": [e["reward"] for e in eps],
               "steps": [e["steps"] for e in eps], "promoted": promoted,
               "accuracy": acc[-len(eps):] if acc else None}
        rungs.append(rec)
        if progress:
            progress(rec)
        if not promoted:
            break
    return rungs


def run_climb_tier(store, *, configs=None, seed: int = 0, trials: int = 1, progress=None, notes: str = "",
                   contestant_factory=None, watch: bool = False, model_id_fn=None) -> int:
    """Each trial is a whole climb on its own seed: different layouts and
    different physics on every rung, so a result holds beyond one draw."""
    from .tier import default_factory
    configs = list(configs or CLIMB_CONFIGS)
    factory = contestant_factory or default_factory
    run_id = store.start_run("climb", trials, configs, notes=notes)
    for trial in range(trials):
        for cfg in configs:
            _climb_one(store, run_id, factory, cfg, seed + trial, trial, watch, progress)
    try:
        store.set_model(run_id, (model_id_fn or (lambda: "organs-only"))())
    except Exception:
        pass
    store.finish_run(run_id)
    return run_id


def _climb_one(store, run_id, factory, cfg, seed, trial, watch, progress) -> None:
    """One contestant's whole climb into the store, rung by rung as it happens. Never raises."""
    done: list[dict] = []

    def rung_done(rec):                              # saved as it happens, so a crash keeps the climb so far
        done.append(rec)
        store.add_result(run_id, f"r{rec['rung']:02d}-{rec['name']}", "promoted", cfg, trial,
                         "pass" if rec["promoted"] else "fail", rec["episodes"], 0.0, {"detail": rec})
        if progress:
            progress({"event": "rung", "config": cfg, "trial": trial, **rec})
    try:
        contestant = factory(cfg, seed)
        try:
            climb(contestant, seed, watch, progress=rung_done)
        finally:
            contestant.close()
        top = max((rec["rung"] for rec in done if rec["promoted"]), default=0)
        store.add_result(run_id, "climb", "reaches the top", cfg, trial, "pass" if top == len(LADDER) else "fail",
                         top, 0.0, {"detail": {"highest": top, "episodes": sum(r["episodes"] for r in done),
                                               "seed": seed, "rungs": done}})
    except Exception as e:
        log.exception("climb %s (trial %d) failed", cfg, trial)
        top = max((rec["rung"] for rec in done if rec["promoted"]), default=0)
        store.add_result(run_id, "climb", "reaches the top", cfg, trial, "error", top, 0.0,
                         {"detail": f"{type(e).__name__}: {e} (after rung {top})"})
