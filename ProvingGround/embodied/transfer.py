"""The transfer test (Phase 10-A): does one lesson carry to related things?

Each scenario has a source world that teaches a lesson, a control world just
like it without the lesson, and a related target world. One learner plays the
source then the target; another plays the control then the target, on the same
layouts. Two measures:

- zero shot: what the lesson learner's forward model predicts about things in
  the target it has never met (a red tile, a door and key of new colours), read
  before it plays there;
- savings (Ebbinghaus): the lesson learner pays less on the target than the
  control one (fewer deaths, else more solved, else fewer steps). The control
  also learned to move, see and use things, so what is saved is the lesson.

Scenarios: lava (red, deadly) -> deadly red floor tiles in a world with no
lava; doors that open with the key of their own colour, from one palette of
colours to another (AlphaTwoDoors)."""
from __future__ import annotations

import logging
from dataclasses import dataclass

from Core.config import setting
from Executive_Drive.WorldModel.cognitive_map import Cell

from .contestants import play_episode
from .grid import GridEnv
from .physics import RuleSet

TRAIN = setting("ALPHA_TRANSFER_TRAIN", 10, "Source (or control) episodes each learner plays before the target.")
TEST = setting("ALPHA_TRANSFER_TEST", 10, "Target-world episodes both learners play.")
HAZARDS = setting("ALPHA_TRANSFER_HAZARDS", 0.15, "Share of free cells that are deadly red tiles in the lava target.")

TRAIN_PALETTE = ("yellow", "purple", "green")
TEST_PALETTE = ("blue", "red", "grey")
TWO_DOORS = {"AlphaTwoDoors-Train-v0": {"palette": TRAIN_PALETTE}, "AlphaTwoDoors-Test-v0": {"palette": TEST_PALETTE}}
TWO_DOORS_MISSION = "open the door that matches your key and get to the goal"
TRANSFER_CONFIGS = ["predictive_organs", "predictive_fused"]

log = logging.getLogger("alpha.transfer")


def _two_doors_class():
    from minigrid.core.grid import Grid
    from minigrid.core.mission import MissionSpace
    from minigrid.core.world_object import Door, Goal, Key
    from minigrid.minigrid_env import MiniGridEnv

    class AlphaTwoDoors(MiniGridEnv):
        """A room split by a wall with two locked doors of different colours; a key
        that fits one of them on the agent's side; the goal beyond."""

        def __init__(self, palette=TRAIN_PALETTE, size: int = 7, max_steps: int | None = None, **kw):
            self.palette = tuple(palette)
            super().__init__(mission_space=MissionSpace(mission_func=lambda: TWO_DOORS_MISSION), grid_size=size,
                             max_steps=max_steps or 10 * size * size, **kw)

        def _gen_grid(self, width, height):
            self.grid = Grid(width, height)
            self.grid.wall_rect(0, 0, width, height)
            split = width // 2
            self.grid.vert_wall(split, 0)
            rows = list(range(1, height - 1))
            a = rows.pop(self._rand_int(0, len(rows)))
            b = rows.pop(self._rand_int(0, len(rows)))
            colours = list(self.palette)
            ca = colours.pop(self._rand_int(0, len(colours)))
            cb = colours[self._rand_int(0, len(colours))]
            self.put_obj(Door(ca, is_locked=True), split, a)
            self.put_obj(Door(cb, is_locked=True), split, b)
            self.put_obj(Goal(), width - 2, height - 2)
            self.place_agent(top=(0, 0), size=(split, height))
            self.place_obj(Key(ca if self._rand_bool() else cb), top=(0, 0), size=(split, height))
            self.mission = TWO_DOORS_MISSION

    return AlphaTwoDoors


def register() -> None:
    import gymnasium as gym
    cls = _two_doors_class()
    for env_id, kw in TWO_DOORS.items():
        if env_id not in gym.registry:
            gym.register(env_id, entry_point=cls, kwargs=kw)


# ---- zero-shot probes: what the model predicts about things it never met --------
def _probe_tiles(model) -> dict:
    red, blue = Cell("floor", "red"), Cell("floor", "blue")
    m = model.motor() or {"forward": "forward"}
    out = {"red_hurt": model.predict(red, None, m["forward"]).hurt,
           "blue_hurt": model.predict(blue, None, m["forward"]).hurt,
           "fears_red": model.hurts(red, None, m["forward"]), "fears_blue": model.hurts(blue, None, m["forward"])}
    out["right"] = out["fears_red"] and not out["fears_blue"]
    return out


def _probe_doors(model) -> dict:
    use = model.use_action(Cell("door", TRAIN_PALETTE[0], "locked"), Cell("key", TRAIN_PALETTE[0])) or "toggle"
    pairs, right = {}, True
    for d in TEST_PALETTE:
        for k in TEST_PALETTE:
            opens = model.predict(Cell("door", d, "locked"), Cell("key", k), use).cell == "door:open"
            pairs[f"{d} door, {k} key"] = opens
            right = right and opens == (d == k)
    return {"use": use, "opens": pairs, "right": right}


@dataclass(frozen=True)
class Scenario:
    name: str
    source: str              # teaches the lesson
    control: str             # the same kind of world without it
    target: str
    target_rules: RuleSet | None
    hazard_rate: float | None
    probe: object


SCENARIOS = {
    # lava (red, deadly) -> deadly red floor tiles; control: the same crossings with walls, no lava
    "lava_to_tiles": Scenario("lava_to_tiles", "MiniGrid-LavaCrossingS9N1-v0", "MiniGrid-SimpleCrossingS9N1-v0",
                              "MiniGrid-SimpleCrossingS9N1-v0", RuleSet(hazards=True), HAZARDS, _probe_tiles),
    # keys open the door of their colour -> new colours; control: one yellow key and door (no colour contrast)
    "door_colours": Scenario("door_colours", "AlphaTwoDoors-Train-v0", "MiniGrid-DoorKey-6x6-v0",
                             "AlphaTwoDoors-Test-v0", None, None, _probe_doors),
}


def _summary(eps: list[dict]) -> dict:
    return {"episodes": len(eps), "solved": sum(e["solved"] for e in eps), "deaths": sum(e["hurt"] for e in eps),
            "steps": sum(e["steps"] for e in eps), "first_steps": eps[0]["steps"] if eps else None,
            "rewards": [e["reward"] for e in eps]}


def _play(env_id, contestant, episodes, seed, watch, rules=None, hazard_rate=None, caption="") -> list[dict]:
    env = GridEnv(env_id, seed, watch=watch, rules=rules, hazard_rate=hazard_rate)
    env.caption = caption
    try:
        return [play_episode(env, contestant, k) for k in range(episodes)]
    finally:
        env.close()


def savings(lesson: dict, control: dict) -> bool:
    """The lesson learner beats the control on the target: fewer deaths, else
    more solved, else fewer steps."""
    for key, better in (("deaths", -1), ("solved", 1), ("steps", -1)):
        if lesson[key] != control[key]:
            return (lesson[key] - control[key]) * better > 0
    return False


def run_scenario(sc: Scenario, cfg: str, factory, seed: int = 0, train: int | None = None,
                 test: int | None = None, watch: bool = False) -> dict:
    train, test = int(train or TRAIN), int(test or TEST)
    target = dict(rules=sc.target_rules, hazard_rate=sc.hazard_rate)
    out = {"scenario": sc.name, "config": cfg, "seed": seed}
    for role, first in (("lesson", sc.source), ("control", sc.control)):
        learner = factory(cfg, seed)
        try:
            out[f"{role}_source"] = _summary(_play(first, learner, train, seed, watch,
                                                   caption=f"{cfg} | {sc.name} | {role}: {first}"))
            model = getattr(learner, "model", None)
            out[f"{role}_probe"] = sc.probe(model) if model is not None else None
            out[role] = _summary(_play(sc.target, learner, test, seed + 1, watch,
                                       caption=f"{cfg} | {sc.name} | {role}: target", **target))
        finally:
            learner.close()
    probe = out["lesson_probe"]
    out["zero_shot"] = bool(probe and probe["right"])
    out["savings"] = savings(out["lesson"], out["control"])
    return out


def run_transfer_tier(store, *, configs=None, scenarios=None, seed: int = 0, trials: int = 1, progress=None,
                      notes: str = "", contestant_factory=None, watch: bool = False, model_id_fn=None) -> int:
    from .tier import default_factory
    configs = list(configs or TRANSFER_CONFIGS)
    names = list(scenarios or SCENARIOS)
    factory = contestant_factory or default_factory
    run_id = store.start_run("transfer", trials, configs, notes=notes)
    for trial in range(trials):
        for name in names:
            for cfg in configs:
                try:
                    rec = run_scenario(SCENARIOS[name], cfg, factory, seed + trial, watch=watch)
                    for check in ("zero_shot", "savings"):
                        value = rec["lesson"]["deaths"] if check == "savings" else None
                        store.add_result(run_id, name, check, cfg, trial, "pass" if rec[check] else "fail",
                                         value, 0.0, {"detail": rec})
                except Exception as e:
                    log.exception("transfer %s/%s failed", name, cfg)
                    rec = {"scenario": name, "config": cfg, "error": f"{type(e).__name__}: {e}"}
                    for check in ("zero_shot", "savings"):
                        store.add_result(run_id, name, check, cfg, trial, "error", None, 0.0, {"detail": rec["error"]})
                if progress:
                    progress({"event": "done", "trial": trial, **rec})
    try:
        store.set_model(run_id, (model_id_fn or (lambda: "organs-only"))())
    except Exception:
        pass
    store.finish_run(run_id)
    return run_id
