"""Who plays a cognitive task (Phase 9a): Alpha's organs alone, the bare model
over chat, or the full mind over chat with its organs' "gut feeling".

Protocol: begin(task), choose(task) -> option, feedback(task, choice, outcome),
close(); `invalid` counts answers that named no option."""
from __future__ import annotations

import json
import os
import random
import re
import shutil
import tempfile

from Core.config import setting
from Core.paths import STATE_DIR
from Executive_Drive.WorldModel.value import ValueSystem

TEMP_MIN = setting("ALPHA_COG_TEMP_MIN", 0.05, "Choice temperature of a mind with no drive to explore.")
TEMP_MAX = setting("ALPHA_COG_TEMP_MAX", 1.0, "Choice temperature of a maximally exploratory mind.")
HABIT_WEIGHT = setting("ALPHA_COG_HABIT_WEIGHT", 0.5, "How much habit strength adds to learned value.")
CHAT_WINDOW = setting("ALPHA_COG_CHAT_WINDOW", 40, "Chat turns a model contestant keeps in view.")
CHAT_MAX_TOKENS = 24
SHORT_REPLY_WORDS = 12      # beyond this, only an explicit "deck C" / "card 3" counts

LIVE_IDENTITY = os.path.join(STATE_DIR, "alpha_identity.json")   # read only


def load_temperament(seed: int = 0):
    """The live Alpha's temperament, or a seeded individual's when there is none."""
    from Self_Drive.Identity import Identity
    try:
        return Identity.load(LIVE_IDENTITY).temperament
    except Exception:
        return Identity.generate(seed=seed).temperament


_KEYWORD = r"(?:deck|option|card|key card|choose|choosing|pick|picking|take|answer)\s*[:#-]?\s*"


def parse_choice(reply: str, options: list[str]) -> str | None:
    """The option a reply names: the whole reply, a keyword ('deck C', 'card 3'),
    or the first standalone mention (an article 'A' before a word is skipped)."""
    text = (reply or "").strip()
    bare = text.strip(" .!*\"'`").lower()
    for o in options:
        if bare == o.lower():
            return o
    alts = "|".join(re.escape(o) for o in options)
    m = re.search(rf"{_KEYWORD}({alts})\b", text, re.IGNORECASE)
    if m:
        return next(o for o in options if o.lower() == m.group(1).lower())
    if len(text.split()) > SHORT_REPLY_WORDS:
        return None             # a stray number in prose is not a choice (the mind drifted)
    for m in re.finditer(rf"\b({alts})\b", text):
        if m.group(1) == "A" and re.match(r"\s+[a-z]", text[m.end():]):
            continue                                   # "A good pick is D"
        return m.group(1)
    return None


class OrganContestant:
    """Alpha's reward organs with Alpha's own temperament: TD value learning
    (dopamine RPE) plus habits, softmax choice with exploration from Openness,
    gains weighted by reward sensitivity and losses by threat sensitivity."""
    name = "organs"

    def __init__(self, temperament, seed: int = 0, adaptive: bool | None = None,
                 override: bool = True):
        from Executive_Drive.Agency.override import HabitOverride
        from Memory_Drive.GraphMemory import GraphMemory
        from Memory_Drive.GraphMemory.embeddings import HashingEmbedder
        from Memory_Drive.Procedural.procedural import ProceduralMemory
        self.t = temperament
        self.rng = random.Random(seed)
        self.value = ValueSystem(alpha=temperament.learning_rate, gamma=0.0, adaptive=adaptive)
        self.override = HabitOverride() if override else None
        self._tmp = tempfile.mkdtemp(prefix="cog_organs_")
        self.memory = GraphMemory(os.path.join(self._tmp, "habits.sqlite"), embedder=HashingEmbedder())
        self.habit = ProceduralMemory(self.memory)
        self.temperature = TEMP_MIN + temperament.exploration * (TEMP_MAX - TEMP_MIN)
        self.invalid = 0

    def begin(self, task) -> None:
        pass

    def choose(self, task) -> str:
        s, opts = task.situation(), task.options(organs=True)
        gate = (self.override.gate if self.override else (lambda s_, a_: 1.0))
        bonus = {a: HABIT_WEIGHT * self.habit.bias(s, a) * gate(s, a) for a in opts}
        return self.value.choose(s, opts, self.temperature, self.rng, bonus)

    def learn(self, situation: str, choice: str, reward: float, scale: float) -> None:
        # Scaled, never clamped: clamping squashed deck B's rare -1150 to -1 and
        # made the catastrophic deck look like the best one.
        r = reward / scale
        r *= self.t.reward_sensitivity if r > 0 else self.t.threat_sensitivity
        rpe = self.value.update(situation, choice, r, situation)
        self.habit.reinforce(situation, choice, r)
        if self.override is not None:
            self.override.observe(situation, choice, rpe)

    def feedback(self, task, choice, outcome) -> None:
        self.learn(task.situation(), choice, outcome.reward, task.reward_scale)

    def gut_feeling(self, task, chat: bool = False) -> str:
        """Learned values as a line of text. With chat=True they are given per
        answer option (a card gets the value of the rule that would pick it), so
        the cortex never has to translate the organs' terms into its own."""
        s = task.situation()
        if chat:
            def val(o):
                qs = [self.value.q(s, oc) for oc in task.organ_choices_for(o)]
                return max(qs) if qs else 0.0
            vals = ", ".join(f"{o} {val(o):+.2f}" for o in task.options(organs=False))
        else:
            vals = ", ".join(f"{a} {self.value.q(s, a):+.2f}" for a in task.options(organs=True))
        return f"Your gut feeling from past outcomes: {vals}."

    def close(self) -> None:
        try:
            self.memory.close()
        finally:
            shutil.rmtree(self._tmp, ignore_errors=True)


class BareChatContestant:
    """The cortex alone: the instructions, then one chat turn per trial carrying
    the last outcome and the new prompt."""
    name = "bare_llm"

    def __init__(self, llm, seed: int = 0):
        self.llm, self.rng = llm, random.Random(seed)
        self.invalid = 0

    def begin(self, task) -> None:
        self.system = {"role": "system", "content": task.instructions}
        self.history: list[dict] = []
        self._last = None

    def choose(self, task) -> str:
        opts = task.options(organs=False)
        user = {"role": "user", "content": (f"{self._last}\n" if self._last else "") + task.prompt()}
        reply = self.llm.chat([self.system, *self.history[-CHAT_WINDOW:], user],
                              max_tokens=CHAT_MAX_TOKENS, temperature=0.2) or ""
        self.history += [user, {"role": "assistant", "content": reply}]
        choice = parse_choice(reply, opts)
        if choice is None:
            self.invalid += 1
            choice = self.rng.choice(opts)
        return choice

    def feedback(self, task, choice, outcome) -> None:
        self._last = outcome.text

    def close(self) -> None:
        pass


class MindSandbox:
    """A full Brain in a throwaway state dir (temp state and library, empty web
    fixture, seeded identity); close() restores the environment and deletes it."""

    def __init__(self, seed: int = 0, adapter_factory=None):
        from ProvingGround.configs import make_adapter
        self._dir = tempfile.mkdtemp(prefix="cog_mind_")
        self._prev = {k: os.environ.get(k) for k in
                      ("ALPHA_STATE_DIR", "ALPHA_LIBRARY_DIR", "ALPHA_LOOKUP_FIXTURE", "ALPHA_IDENTITY_SEED")}
        fixture = os.path.join(self._dir, "web_fixture.json")
        with open(fixture, "w", encoding="utf-8") as f:
            json.dump({"pages": []}, f)
        os.environ.update({"ALPHA_STATE_DIR": self._dir,
                           "ALPHA_LIBRARY_DIR": os.path.join(self._dir, "library"),
                           "ALPHA_LOOKUP_FIXTURE": fixture, "ALPHA_IDENTITY_SEED": str(seed)})
        self.adapter = (adapter_factory or make_adapter)("full", self._dir)

    def turn(self, text: str) -> str:
        return self.adapter.turn(text).reply

    def close(self) -> None:
        try:
            self.adapter.close()
        finally:
            for k, v in self._prev.items():
                if v is None:
                    os.environ.pop(k, None)
                else:
                    os.environ[k] = v
            shutil.rmtree(self._dir, ignore_errors=True)


class MindContestant:
    """The full mind in a sandbox, over chat, with its organs' learned values in
    view; the organs learn from every outcome whatever the mind chose."""
    name = "full"

    def __init__(self, temperament, seed: int = 0, adapter_factory=None):
        self.organs = OrganContestant(temperament, seed)
        self.rng = random.Random(seed)
        self.invalid = 0
        self.sandbox = MindSandbox(seed, adapter_factory)
        self.adapter = self.sandbox.adapter

    def begin(self, task) -> None:
        self._intro, self._last, self._organ_choices = task.instructions, None, []

    def choose(self, task) -> str:
        opts = task.options(organs=False)
        parts = [p for p in (self._intro, self._last, task.prompt(),
                             f"({self.organs.gut_feeling(task, chat=True)})") if p]
        self._intro = None
        reply = self.adapter.turn("\n".join(parts)).reply
        choice = parse_choice(reply, opts)
        if choice is None:
            self.invalid += 1
            organ = self.organs.choose(task)               # fall back on the gut
            choice = next((o for o in opts if task.organ_choices_for(o) and organ in task.organ_choices_for(o)),
                          self.rng.choice(opts))
        self._organ_choices = task.organ_choices_for(choice)
        return choice

    def feedback(self, task, choice, outcome) -> None:
        self._last = outcome.text
        for oc in self._organ_choices:
            self.organs.learn(task.situation(), oc, outcome.reward, task.reward_scale)

    def close(self) -> None:
        try:
            self.sandbox.close()
        finally:
            self.organs.close()


def play(task, contestant) -> dict:
    """Play a task to the end; returns its metrics plus the invalid-answer count."""
    contestant.begin(task)
    while not task.done:
        choice = contestant.choose(task)
        outcome = task.act(choice)
        contestant.feedback(task, choice, outcome)
    return {**task.metrics(), "invalid": getattr(contestant, "invalid", 0)}
