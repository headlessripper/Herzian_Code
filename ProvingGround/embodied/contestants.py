"""Who plays a gridworld (Phase 9b): Alpha's organs with the cognitive map,
the organs without it, a random walker, the bare model and the full mind.

Protocol: begin_episode(view), act(view) -> action, feedback(action, view,
reward, done), end_episode(), close(); `invalid` counts unparseable answers."""
from __future__ import annotations

import hashlib
import os
import random
import shutil
import tempfile
from dataclasses import dataclass

from Core.config import setting
from Core.system_msg import render
from Executive_Drive.WorldModel.cognitive_map import CognitiveMap, Target
from Executive_Drive.WorldModel.forward_model import CONFIDENT, ForwardModel
from Executive_Drive.WorldModel.value import ValueSystem
from ProvingGround.cognition.contestants import (CHAT_MAX_TOKENS, CHAT_WINDOW, HABIT_WEIGHT, TEMP_MAX,
                                                 TEMP_MIN, MindSandbox, parse_choice)

from .grid import ACTIONS, describe_outcome, optic_flow, render_view

GAMMA = setting("ALPHA_GRID_GAMMA", 0.9, "Discount on future reward between subgoals in the grid tier.")
STEP_COST = setting("ALPHA_GRID_STEP_COST", 0.01, "Cost per step the grid organs learn from (time is effort).")
TERMINAL = "end"
INTERACT = {"key": "pickup", "ball": "pickup", "box": "pickup", "door": "toggle"}
MAX_OPTION_TRIES = 8


class _Organs:
    """Value (TD, volatility-adaptive) + habits + habit override, with Alpha's
    temperament: exploration from Openness, gains and losses weighted."""

    def __init__(self, temperament, seed: int, gamma: float):
        from Executive_Drive.Agency.override import HabitOverride
        from Memory_Drive.GraphMemory import GraphMemory
        from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
        from Memory_Drive.Procedural.procedural import ProceduralMemory
        self.t, self.rng = temperament, random.Random(seed)
        self.value = ValueSystem(alpha=temperament.learning_rate, gamma=gamma)
        self.override = HabitOverride()
        self._tmp = tempfile.mkdtemp(prefix="grid_organs_")
        self.memory = GraphMemory(os.path.join(self._tmp, "habits.sqlite"), embedder=HashingEmbedder())
        self.habit = ProceduralMemory(self.memory)
        self.temperature = TEMP_MIN + temperament.exploration * (TEMP_MAX - TEMP_MIN)

    def choose(self, state: str, options: list[str]) -> str:
        bonus = {a: HABIT_WEIGHT * self.habit.bias(state, a) * self.override.gate(state, a) for a in options}
        return self.value.choose(state, options, self.temperature, self.rng, bonus)

    def learn(self, state: str, action: str, reward: float, next_state: str) -> float:
        r = reward * (self.t.reward_sensitivity if reward > 0 else self.t.threat_sensitivity)
        rpe = self.value.update(state, action, r, next_state)
        self.habit.reinforce(state, action, r)
        self.override.observe(state, action, rpe)
        return rpe

    def close(self) -> None:
        try:
            self.memory.close()
        finally:
            shutil.rmtree(self._tmp, ignore_errors=True)


@dataclass
class _Option:
    state: str
    kind: str
    target: Target
    reward: float = 0.0
    steps: int = 0
    used: bool = False
    use: str | None = None              # how it will be used once faced


class MapOrganContestant:
    """The cognitive map holds this episode's place; the value system chooses
    subgoals (goal, key, door, unexplored space) and learns their worth across
    episodes: the schema (Tse et al., 2007), over options (Botvinick et al., 2009)."""
    name = "map_organs"

    def __init__(self, temperament, seed: int = 0):
        self.organs = _Organs(temperament, seed, GAMMA)
        self.map = CognitiveMap()
        self.option: _Option | None = None
        self.planned = "left"
        self.invalid = 0

    def begin_episode(self, view) -> None:
        self.map.clear()
        self.map.observe(view)
        self.option = None

    def state(self) -> str:
        doors = sorted({c.state for c in self.map.cells.values() if c.kind == "door"})
        goal = any(c.kind == "goal" for c in self.map.cells.values())
        carry = self.map.carrying.kind if self.map.carrying else "nothing"
        return f"carry {carry}; doors {','.join(doors) or 'none'}; goal {'seen' if goal else 'unseen'}"

    def _options(self) -> dict:
        out, targets = {}, [t for t in self.map.targets() if self._wanted(t)]
        for kind in sorted({t.kind for t in targets}):
            best = self.map.route_to_any([t for t in targets if t.kind == kind])
            if best is not None:
                out[kind] = best
        return out

    def _wanted(self, target) -> bool:
        """Whether a target is worth going to: everything, for the innate organs."""
        return True

    def _resolved(self, o: _Option) -> bool:
        cell = self.map.cells.get(o.target.pos)
        if o.kind == "frontier":
            return cell is not None
        if o.kind in INTERACT:
            return o.used or cell is None or cell.kind != o.kind
        return False                                   # the goal: arriving ends the episode

    def _next_action(self, o: _Option) -> str | None:
        if self._resolved(o):
            return None
        route = self.map.route(o.target)
        if route is None:
            return None
        if route:
            return route[0]
        o.use = self._use_action(o)
        return o.use

    def _use_action(self, o: _Option) -> str | None:
        """How to use a thing once facing it: innate for these organs."""
        return INTERACT.get(o.kind)

    def _observe(self, action, view) -> None:
        self.map.note_action(action)
        self.map.observe(view)

    def _start(self) -> bool:
        opts = self._options()
        if not opts:
            return False
        s = self.state()
        kind = self.organs.choose(s, list(opts))
        self.option = _Option(s, kind, opts[kind][0])
        return True

    def _finish(self, next_state: str) -> None:
        o, self.option = self.option, None
        self.organs.learn(o.state, o.kind, o.reward - STEP_COST * o.steps, next_state)

    def act(self, view) -> str:
        self.planned = "left"                          # nothing known to go to: look around
        for _ in range(MAX_OPTION_TRIES):
            if self.option is None and not self._start():
                break
            a = self._next_action(self.option)
            if a is not None:
                self.planned = a
                break
            self._finish(self.state())
        return self.planned

    def feedback(self, action, view, reward, done) -> None:
        o = self.option
        if o is not None:
            if o.use is not None and action == o.use and self.map.front() == o.target.pos:
                o.used = True
            o.reward += reward
            o.steps += 1
        self._observe(action, view)
        if done and self.option is not None:
            self._finish(TERMINAL)

    def end_episode(self) -> None:
        self.option = None

    def gut_feeling(self) -> str:
        o = self.option
        if o is None:
            return "Your sense of place has no goal yet: look around."
        what = {"frontier": "unexplored space", "goal": "the goal",
                "novelty": "something it cannot predict yet"}.get(
            o.kind, f"the {o.target.colour} {o.kind}".replace("  ", " "))
        return f"Your sense of place says: go to {what}; next step: {self.planned}."

    def close(self) -> None:
        self.organs.close()


class PredictiveOrganContestant(MapOrganContestant):
    """The map organs without innate physics: Alpha's predictive-coding network
    learns what blocks it and how to use things from its own prediction errors
    (a forward model), curiosity tries what it cannot yet predict (babbling),
    and the map plans with what it has learned. Self-motion comes from optic
    flow; sleep replays each episode.

    Predictions by analogy (Phase 10-A) are trusted until they leave it stuck:
    when no subgoal is left, it doubts them for the rest of the episode and
    tests what it has only inferred, since a wrong guess that is trusted is
    never tried and so never corrected."""
    name = "predictive_organs"

    def __init__(self, temperament, seed: int = 0, plastic: bool = True, features: bool = True):
        super().__init__(temperament, seed)
        self.model = ForwardModel(plastic=plastic, features=features)
        if not plastic:
            self.name = "predictive_frozen"             # the ablation: everything but the network's learning
        elif not features:
            self.name = "predictive_fused"              # the 9b-D control: one label per kind of thing
        self.map = CognitiveMap(physics=self.model)
        self.episode_accuracy: list = []
        self._view = None
        self.doubt = False                              # stuck: trust experience, not analogy

    def begin_episode(self, view) -> None:
        self.doubt = False
        super().begin_episode(view)
        self._view = view

    def _use_action(self, o) -> str | None:
        if o.kind == "novelty":
            return None                                 # facing it, curiosity takes over
        return self.model.use_action(self.map.cells.get(o.target.pos), self.map.carrying, exact=self.doubt)

    def _wanted(self, target) -> bool:
        """Skip a thing it confidently knows it cannot use (a door its key does
        not fit), so it goes elsewhere instead of facing it for ever."""
        if target.kind not in INTERACT:
            return True
        cell = self.map.cells.get(target.pos)
        return self._unknown(cell) or self.model.use_action(cell, self.map.carrying, exact=self.doubt) is not None

    def _unknown(self, cell) -> bool:
        carrying = self.map.carrying
        return max((self.model.uncertainty(cell, carrying, a, exact=self.doubt) for a in ACTIONS
                    if not self.model.hurts(cell, carrying, a)), default=0.0) > CONFIDENT

    def _novelty(self):
        """The nearest seen thing whose outcomes it cannot predict yet: information
        is a goal in itself (the epistemic drive of active inference)."""
        here = self.map.pos
        unknown: dict = {}                              # one verdict per kind of thing
        found = [Target("novelty", p, c.colour, c.state) for p, c in self.map.cells.items()
                 if p != here and c.kind != "unseen"
                 and unknown.setdefault((c.kind, c.colour, c.state), self._unknown(c))]
        return self.map.route_to_any(found)

    def _options(self) -> dict:
        out = super()._options()
        best = self._novelty()
        if best is not None:
            out["novelty"] = best
        return out

    def _resolved(self, o) -> bool:
        if o.kind == "novelty":
            cell = self.map.cells.get(o.target.pos)
            return cell is None or not self._unknown(cell)
        return super()._resolved(o)

    def act(self, view) -> str:
        self._view = view
        cell, carrying = self.map.cells.get(self.map.front()), self.map.carrying
        doubt = {a: self.model.uncertainty(cell, carrying, a, exact=self.doubt) for a in ACTIONS
                 if not self.model.hurts(cell, carrying, a)}       # never twice what hurt
        most = max(doubt.values(), default=0.0)
        if most > CONFIDENT:                            # babble: find out what this does
            self.planned = self.organs.rng.choice([a for a, d in doubt.items() if d == most])
            return self.planned
        if self.model.motor(carrying) is None:          # it does not know how to move: try anything safe
            self.planned = self.organs.rng.choice(list(doubt) or ACTIONS)
            return self.planned
        planned = super().act(view)
        if self.option is None and not self.doubt:      # nowhere left to go: question the analogies
            self.doubt = True
            planned = self.act(view)
        return planned

    def _observe(self, action, view) -> None:
        front, cell, carrying = self.map.front(), self.map.cells.get(self.map.front()), self.map.carrying
        turned = {3: "left", 1: "right"}.get((int(view.direction) - self.map.dir) % 4, "none")
        moved = False
        if turned == "none":                            # one effect per action: a turn never moves
            moved = optic_flow(self._view, view)
            if moved is None:                           # vision can't tell: trust experience, not analogy
                k = self.model.known(cell, carrying, action, exact=True)
                moved = k is not None and k.move >= 0.5
        self.map.note_action(action)
        self.map.observe(view, moved=moved)
        after = cell if moved else self.map.cells.get(front)
        self.model.learn(cell, carrying, action, moved, after, view.carrying, turned=turned, hurt=view.hurt)
        self._view = view

    def end_episode(self) -> None:
        super().end_episode()
        self.episode_accuracy.append(self.model.take_accuracy())
        self.model.sleep()


class RawOrganContestant:
    """The same organs without a map: TD over single actions keyed on the raw view.
    The baseline for what the cognitive map adds."""
    name = "raw_organs"

    def __init__(self, temperament, seed: int = 0):
        self.organs = _Organs(temperament, seed, GAMMA)
        self.invalid = 0
        self._s = TERMINAL

    @staticmethod
    def _state(view) -> str:
        return "view " + hashlib.sha1(f"{view.direction}|{render_view(view)}".encode()).hexdigest()[:12]

    def begin_episode(self, view) -> None:
        self._s = self._state(view)

    def act(self, view) -> str:
        return self.organs.choose(self._s, ACTIONS)

    def feedback(self, action, view, reward, done) -> None:
        nxt = TERMINAL if done else self._state(view)
        self.organs.learn(self._s, action, reward - STEP_COST, nxt)
        self._s = nxt

    def end_episode(self) -> None:
        pass

    def close(self) -> None:
        self.organs.close()


class RandomWalker:
    """Uniform over the five actions: the floor every contestant must beat."""
    name = "random"

    def __init__(self, seed: int = 0):
        self.rng, self.invalid = random.Random(seed), 0

    def begin_episode(self, view) -> None:
        pass

    def act(self, view) -> str:
        return self.rng.choice(ACTIONS)

    def feedback(self, action, view, reward, done) -> None:
        pass

    def end_episode(self) -> None:
        pass

    def close(self) -> None:
        pass


_ACTION_LIST = "Actions: " + ", ".join(ACTIONS) + "."


class GridChatContestant:
    """The cortex alone: the rules, then one chat turn per step with what just
    happened and what it sees now."""
    name = "bare_llm"

    def __init__(self, llm, seed: int = 0):
        self.llm, self.rng, self.invalid = llm, random.Random(seed), 0

    def begin_episode(self, view) -> None:
        self.system = {"role": "system", "content": render("grid/instructions", mission=view.mission)}
        self.history: list[dict] = []
        self._last, self._view = None, view

    def act(self, view) -> str:
        self._view = view
        text = "\n".join(p for p in (self._last, render_view(view), _ACTION_LIST) if p)
        user = {"role": "user", "content": text}
        reply = self.llm.chat([self.system, *self.history[-CHAT_WINDOW:], user],
                              max_tokens=CHAT_MAX_TOKENS, temperature=0.2) or ""
        self.history += [user, {"role": "assistant", "content": reply}]
        choice = parse_choice(reply, ACTIONS)
        if choice is None:
            self.invalid += 1
            choice = self.rng.choice(ACTIONS)
        return choice

    def feedback(self, action, view, reward, done) -> None:
        self._last = describe_outcome(action, self._view, view, reward)

    def end_episode(self) -> None:
        pass

    def close(self) -> None:
        pass


class GridMindContestant:
    """The full mind in a sandbox, over chat, with its cognitive map and its
    organs' suggested next step in view; the organs map and learn from every step
    whatever the mind chose. One mind for all episodes, so it can remember them."""
    name = "full"

    def __init__(self, temperament, seed: int = 0, adapter_factory=None):
        self.organs = MapOrganContestant(temperament, seed)
        self.sandbox = MindSandbox(seed, adapter_factory)
        self.rng, self.invalid = random.Random(seed), 0

    def begin_episode(self, view) -> None:
        self.organs.begin_episode(view)
        self._intro = render("grid/instructions", mission=view.mission)
        self._last, self._view = None, view

    def act(self, view) -> str:
        self._view = view
        suggestion = self.organs.act(view)
        turn = render("grid/mind_turn", map=self.organs.map.render(), feeling=self.organs.gut_feeling())
        parts = [p for p in (self._intro, self._last, render_view(view), turn) if p]
        self._intro = None
        choice = parse_choice(self.sandbox.turn("\n".join(parts)), ACTIONS)
        if choice is None:
            self.invalid += 1
            choice = suggestion                      # fall back on the sense of place
        return choice

    def feedback(self, action, view, reward, done) -> None:
        self._last = describe_outcome(action, self._view, view, reward)
        self.organs.feedback(action, view, reward, done)

    def end_episode(self) -> None:
        self.organs.end_episode()

    def close(self) -> None:
        try:
            self.sandbox.close()
        finally:
            self.organs.close()


def play_episode(env, contestant, episode: int) -> dict:
    """One episode to the end (success or MiniGrid's step limit)."""
    view = env.reset(episode)
    contestant.begin_episode(view)
    total, steps, done = 0.0, 0, False
    while not done:
        action = contestant.act(view)
        view, reward, done = env.step(action)
        steps += 1
        total += reward
        contestant.feedback(action, view, reward, done)
    contestant.end_episode()
    return {"solved": total > 0, "reward": total, "steps": steps, "hurt": bool(view.hurt)}
