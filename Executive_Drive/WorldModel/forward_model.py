"""ForwardModel: Alpha's learned physics (Phase 9b-C).

The cerebellum and cortex predict what an action will do (a forward model) and
learn from the error; the brain uses those predictions to simulate before it
acts. This organ is Alpha's predictive-coding network used that way: given the
thing in front, what is carried and an action, it predicts whether you will move,
what that thing will look like afterwards and what you will carry. It learns
every step from its own prediction error, replays the day in sleep, and knows
where it is still unsure, which is what curiosity follows.

One small network per motor command, as in the cerebellum's paired forward
models (MOSAIC; Wolpert & Kawato, 1998; Haruno et al., 2001): a single network
over every action had to learn conjunctions ("forward AND floor means you move")
and settled on "nothing ever changes"; per action each mapping is nearly linear
and is learned in a few hundred steps."""
from __future__ import annotations

from dataclasses import dataclass

import numpy as np

from Core.config import setting

HIDDEN = setting("ALPHA_FWD_HIDDEN", 32, "Hidden units in the learned forward model.")
ETA = setting("ALPHA_FWD_ETA", 0.2, "Learning rate of the forward model (0.5 diverged in testing).")
HELDOUT = setting("ALPHA_FWD_HELDOUT", 0.1, "Share of experience the forward model never trains on (judges sleep).")
ERROR_RATE = setting("ALPHA_FWD_ERROR_RATE", 0.5, "How fast the felt uncertainty of a situation follows its errors.")
SLEEP_S = setting("ALPHA_FWD_SLEEP_S", 1.0, "Most seconds the forward model replays between episodes.")
CONFIDENT = setting("ALPHA_FWD_CURIOSITY", 0.25,
                    "Uncertainty above which an outcome is unknown: curiosity tries it, plans do not rely on it.")

CELLS = ["unseen", "empty", "wall", "floor", "goal", "key", "ball", "box", "lava",
         "door:open", "door:closed", "door:locked"]
CARRIED = ["nothing", "key", "ball", "box"]
ACTIONS = ["left", "right", "forward", "pickup", "toggle"]
_IN = len(CELLS) + len(CARRIED) + 1          # + a constant input (bias; keeps in >= out)
_OUT = 1 + len(CELLS) + len(CARRIED)


def category(cell) -> str:
    if cell is None:
        return "unseen"
    name = f"door:{cell.state}" if cell.kind == "door" else cell.kind
    return name if name in CELLS else "unseen"


def carried(cell) -> str:
    return cell.kind if cell is not None and cell.kind in CARRIED else "nothing"


def _onehot(i: int, n: int) -> np.ndarray:
    v = np.zeros(n, dtype=np.float32)
    v[i] = 1.0
    return v


@dataclass(frozen=True)
class Prediction:
    move: float          # how sure it is that you will move
    cell: str            # the category the thing in front will have
    carrying: str        # what you will carry


class ForwardModel:
    def __init__(self, hidden: int = HIDDEN, eta: float = ETA, heldout: float = HELDOUT):
        from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory
        self.nets = {a: PredictiveCodingMemory(sizes=[_IN, hidden, _OUT], eta=eta, delta=False, center=False,
                                               heldout_frac=heldout, device="cpu") for a in ACTIONS}
        self.errors: dict[tuple, float] = {}
        self._cache: dict[tuple, Prediction] = {}
        self._right = self._seen = 0

    @staticmethod
    def _x(cell, carrying) -> np.ndarray:
        return np.concatenate([_onehot(CELLS.index(category(cell)), len(CELLS)),
                               _onehot(CARRIED.index(carried(carrying)), len(CARRIED)),
                               np.ones(1, dtype=np.float32)])

    @staticmethod
    def _y(moved, cell_after, carrying_after) -> np.ndarray:
        return np.concatenate([[1.0 if moved else 0.0],
                               _onehot(CELLS.index(category(cell_after)), len(CELLS)),
                               _onehot(CARRIED.index(carried(carrying_after)), len(CARRIED))]).astype(np.float32)

    @staticmethod
    def _key(cell, carrying, action) -> tuple:
        return (category(cell), carried(carrying), action)

    def predict(self, cell, carrying, action) -> Prediction:
        key = self._key(cell, carrying, action)
        if key not in self._cache:
            p = self.nets[action].predict(self._x(cell, carrying))
            self._cache[key] = Prediction(float(p[0]), CELLS[int(np.argmax(p[1:1 + len(CELLS)]))],
                                          CARRIED[int(np.argmax(p[1 + len(CELLS):]))])
        return self._cache[key]

    def learn(self, cell, carrying, action, moved, cell_after, carrying_after) -> bool:
        """Predict, compare, learn. Returns whether the prediction was right."""
        p = self.predict(cell, carrying, action)
        right = ((p.move >= 0.5) == bool(moved) and p.cell == category(cell_after)
                 and p.carrying == carried(carrying_after))
        key = self._key(cell, carrying, action)
        old = self.errors.get(key, 1.0)
        self.errors[key] = old + ERROR_RATE * ((0.0 if right else 1.0) - old)
        self.nets[action].learn(self._x(cell, carrying), self._y(moved, cell_after, carrying_after))
        self._cache.clear()
        self._seen += 1
        self._right += right
        return right

    def uncertainty(self, cell, carrying, action) -> float:
        return self.errors.get(self._key(cell, carrying, action), 1.0)

    def can_enter(self, cell, carrying=None) -> bool:
        return (cell is not None and self.uncertainty(cell, carrying, "forward") <= CONFIDENT
                and self.predict(cell, carrying, "forward").move >= 0.5)

    def use_action(self, cell, carrying) -> str | None:
        """The action it confidently predicts will change the thing in front or
        what you carry (open a door, pick up a key); None if it knows none."""
        for a in ACTIONS:
            if a == "forward" or self.uncertainty(cell, carrying, a) > CONFIDENT:
                continue
            p = self.predict(cell, carrying, a)
            if p.cell != category(cell) or p.carrying != carried(carrying):
                return a
        return None

    def sleep(self) -> dict:
        """Replay the day; rolled back by the network if held-out predictions got worse."""
        stats = {a: net.replay(budget_s=SLEEP_S / len(self.nets)) for a, net in self.nets.items()}
        self._cache.clear()
        return {"rolled_back": any(st["rolled_back"] for st in stats.values()), "per_action": stats}

    def take_accuracy(self) -> float | None:
        """Share of right predictions since the last call (None if none were made)."""
        acc = self._right / self._seen if self._seen else None
        self._right = self._seen = 0
        return acc
