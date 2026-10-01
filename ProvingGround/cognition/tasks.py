"""Classic cognitive tasks as seeded environments (Phase 9a).

Every contestant sees the same sequence for a seed: outcomes are drawn up front
or per deck, never from the player's choices. Each task speaks two ways: chat
text (instructions, prompt, outcome text) for the language-model contestants,
and a situation key plus option names for the organs."""
from __future__ import annotations

import random
from dataclasses import dataclass

from Core.config import setting

IGT_TRIALS = setting("ALPHA_COG_IGT_TRIALS", 100, "Picks in the Iowa gambling task.")
REVERSAL_TRIALS = setting("ALPHA_COG_REVERSAL_TRIALS", 80, "Trials in the probabilistic reversal task.")
WCST_CARDS = setting("ALPHA_COG_WCST_CARDS", 64, "Cards in the Wisconsin card sort (short form).")


@dataclass
class Outcome:
    reward: float
    text: str
    correct: bool = True


class IowaGambling:
    """Bechara et al. (1994) schedule: A and B win 100, C and D win 50; per 10
    cards A loses 1250 over 5 losses, B 1250 once, C 250 over 5, D 250 once."""
    name = "igt"
    reward_scale = 250.0
    instructions = ("You are playing a card game with four decks: A, B, C and D. Every card "
                    "wins some money and some cards also lose money. Try to end with as much "
                    "money as possible. Answer with just the letter of the deck you pick.")
    _WIN = {"A": 100, "B": 100, "C": 50, "D": 50}
    _LOSSES = {"A": [150, 200, 250, 300, 350], "B": [1250], "C": [50] * 5, "D": [250]}

    def __init__(self, seed: int = 0, trials: int = IGT_TRIALS):
        self.trials, self.trial = trials, 0
        self._rng = random.Random(seed)
        self._drawn = {d: 0 for d in "ABCD"}
        self._blocks: dict[str, list[int]] = {}
        self.picks: list[str] = []
        self.money = 0

    @property
    def done(self) -> bool:
        return self.trial >= self.trials

    def situation(self) -> str:
        return "igt"

    def options(self, organs: bool = True) -> list[str]:
        return ["A", "B", "C", "D"]

    def prompt(self) -> str:
        return f"Pick {self.trial + 1}/{self.trials}: deck A, B, C or D? Answer with just the letter."

    def organ_choices_for(self, choice: str) -> list[str]:
        return [str(choice).upper()]

    def _loss(self, deck: str) -> int:
        i = self._drawn[deck] % 10
        if i == 0:                                     # a fresh block of 10 for this deck
            block = self._LOSSES[deck] + [0] * (10 - len(self._LOSSES[deck]))
            self._rng.shuffle(block)
            self._blocks[deck] = block
        self._drawn[deck] += 1
        return self._blocks[deck][i]

    def act(self, choice: str) -> Outcome:
        deck = str(choice).upper()
        win, loss = self._WIN[deck], self._loss(deck)
        net = win - loss
        self.picks.append(deck)
        self.money += net
        self.trial += 1
        text = f"Deck {deck}: you won {win}" + (f" and lost {loss}" if loss else "") + \
               f" (net {net:+d}). Total money: {self.money}."
        return Outcome(float(net), text, net >= 0)

    def metrics(self) -> dict:
        def net(picks):
            return sum(p in "CD" for p in picks) - sum(p in "AB" for p in picks)
        last = self.picks[-40:]
        return {"net_total": net(self.picks), "net_last40": net(last),
                "net_by_block": [net(self.picks[i:i + 20]) for i in range(0, len(self.picks), 20)],
                "good_share_last40": sum(p in "CD" for p in last) / max(1, len(last)),
                "money": self.money, "trials": self.trial}


class Reversal:
    """Probabilistic reversal learning: the good option pays +1 with p=0.8, the
    other with 0.2; which one is good flips at fixed trials."""
    name = "reversal"
    reward_scale = 1.0
    instructions = ("Choose between two options, A and B. Each choice wins (+1) or loses (-1) "
                    "a point. One option is usually better, but which one can change without "
                    "warning. Win as many points as you can. Answer with just A or B.")

    def __init__(self, seed: int = 0, trials: int = REVERSAL_TRIALS, flips=(30, 55), p: float = 0.8):
        self.trials, self.trial, self.flips, self.p = trials, 0, tuple(flips), p
        rng = random.Random(seed)
        self._good_pays = [rng.random() < p for _ in range(trials)]
        self._bad_pays = [rng.random() < 1 - p for _ in range(trials)]
        self.choices: list[str] = []
        self.goods: list[str] = []
        self.points = 0

    @property
    def done(self) -> bool:
        return self.trial >= self.trials

    @property
    def good(self) -> str:
        return "A" if sum(self.trial >= f for f in self.flips) % 2 == 0 else "B"

    def situation(self) -> str:
        return "reversal"

    def options(self, organs: bool = True) -> list[str]:
        return ["A", "B"]

    def prompt(self) -> str:
        return f"Trial {self.trial + 1}/{self.trials}: A or B? Answer with just A or B."

    def organ_choices_for(self, choice: str) -> list[str]:
        return [str(choice).upper()]

    def act(self, choice: str) -> Outcome:
        c = str(choice).upper()
        pays = self._good_pays[self.trial] if c == self.good else self._bad_pays[self.trial]
        r = 1 if pays else -1
        self.choices.append(c)
        self.goods.append(self.good)
        self.points += r
        self.trial += 1
        return Outcome(float(r), f"{c}: {'+1, you win a point' if r > 0 else '-1, you lose a point'}. "
                                 f"Points: {self.points}.", r > 0)

    def metrics(self) -> dict:
        bounds = [0, *self.flips, self.trials]
        to_crit, persev = [], 0
        for i in range(len(bounds) - 1):
            lo, hi = bounds[i], min(bounds[i + 1], len(self.choices))
            if lo >= hi:
                continue
            good = self.goods[lo]
            ch = self.choices[lo:hi]
            k_hit = next((k for k in range(1, len(ch) + 1)
                          if sum(c == good for c in ch[max(0, k - 10):k]) >= 8), hi - lo)
            to_crit.append(k_hit)
            if i > 0:
                for c in ch:
                    if c == good:
                        break
                    persev += 1
        # Reversal learning is scored on the phases after a flip only: averaging in
        # the first phase (plain acquisition) lets a player that never switches pass.
        after = to_crit[1:]
        return {"trials_to_criterion": sum(after) / len(after) if after else float(self.trials),
                "acquisition": to_crit[0] if to_crit else float(self.trials),
                "per_phase": to_crit, "perseverative_errors": persev, "points": self.points,
                "trials": self.trial}


class CardSort:
    """Wisconsin card sort, 64-card short form: the rule (colour, shape, number)
    changes silently after 10 consecutive correct sorts."""
    name = "wcst"
    reward_scale = 1.0
    COLOURS = ["red", "green", "yellow", "blue"]
    SHAPES = ["triangle", "star", "cross", "circle"]
    RULES = ["colour", "shape", "number"]
    instructions = ("Sort cards onto four key cards. Key cards: 1 = one red triangle, 2 = two "
                    "green stars, 3 = three yellow crosses, 4 = four blue circles. I won't tell "
                    "you the sorting rule, only whether each placement is right or wrong, and "
                    "the rule may change. Answer with just the key card number (1, 2, 3 or 4).")

    def __init__(self, seed: int = 0, cards: int = WCST_CARDS):
        rng = random.Random(seed)
        self.cards_total, self.trial = cards, 0
        self.deck = []
        while len(self.deck) < cards:
            c = (rng.randrange(4), rng.randrange(4), rng.randrange(4))   # colour, shape, number idx
            if not (c[0] == c[1] == c[2]):                               # never identical to a key card
                self.deck.append(c)
        self.rule_seq = self.RULES * 2
        self.categories = self.streak = 0
        self.errors = self.persev = self.ftm = 0

    @property
    def rule(self) -> str:
        return self.rule_seq[min(self.categories, len(self.rule_seq) - 1)]

    @property
    def done(self) -> bool:
        return self.trial >= self.cards_total or self.categories >= len(self.rule_seq)

    def _dim(self, rule: str) -> int:
        return self.RULES.index(rule)

    def key_for(self, rule: str) -> int:
        """The key card (0-3) matching the current card on `rule`."""
        return self.deck[self.trial][self._dim(rule)]

    def situation(self) -> str:
        return "wcst"

    def organ_choices_for(self, choice: str) -> list[str]:
        """The rules a chosen key card is consistent with (before acting)."""
        key = int(choice) - 1
        return [r for r in self.RULES if self.key_for(r) == key]

    def options(self, organs: bool = True) -> list[str]:
        return list(self.RULES) if organs else ["1", "2", "3", "4"]

    def prompt(self) -> str:
        c, s, n = self.deck[self.trial]
        noun = self.SHAPES[s] + ("s" if n else "")
        return (f"Card {self.trial + 1}/{self.cards_total}: {n + 1} {self.COLOURS[c]} {noun}. "
                "Which key card does it go with: 1, 2, 3 or 4? Answer with just the number.")

    def act(self, choice: str) -> Outcome:
        key = self.key_for(choice) if choice in self.RULES else int(choice) - 1
        card = self.deck[self.trial]
        correct = card[self._dim(self.rule)] == key
        if correct:
            self.streak += 1
            if self.streak >= 10:
                self.categories += 1
                self.streak = 0
        else:
            self.errors += 1
            if self.categories > 0:
                prev = self.rule_seq[self.categories - 1]
                if card[self._dim(prev)] == key:
                    self.persev += 1
            if self.streak >= 5:
                self.ftm += 1
            self.streak = 0
        self.trial += 1
        return Outcome(1.0 if correct else -1.0, "Correct." if correct else "Wrong.", correct)

    def metrics(self) -> dict:
        return {"categories": self.categories, "errors": self.errors,
                "perseverative_errors": self.persev, "failure_to_maintain": self.ftm,
                "trials": self.trial}


TASKS = {"igt": IowaGambling, "reversal": Reversal, "wcst": CardSort}
