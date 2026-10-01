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
and is learned in a few hundred steps.

It also learns what turns you and what hurts (Phase 9b-D), so it can find its
own motor map when the actions are shuffled (like adapting to prism goggles),
and keeps a pain memory: one touch of something harmful is enough, as in
one-trial aversive learning (the amygdala; the Garcia effect). Like real
avoidance, that memory also prevents unlearning the fear. Pain is also
rehearsed into the network, as arousal strengthens the memory of a harmful
event (McGaugh, 2004), so the lesson is in the weights that generalize and not
only in the list of things that hurt. Rehearsal is interleaved with ordinary
experience, at the time and again in every sleep (complementary learning
systems; McClelland et al., 1995): massed on its own it made everything new
look harmful, and was then forgotten.

When confident predictions start failing, the world has changed: like the
locus coeruleus's noradrenaline "network reset" on unexpected uncertainty (Yu &
Dayan, 2005; Bouret & Sara, 2005) every situation becomes uncertain again, so
curiosity re-tests what it thought it knew instead of trusting stale rules.

It sees what a thing is made of (Phase 10-A): its kind, colour and state, what
is carried and whether that is the same colour, not one label per kind of thing.
Generalization follows shared features (Shepard, 1987): the same weights that
learn "lava hurts" partly learn "red hurts", so a red tile never touched is
feared, and "a key opens the door of its colour" carries to colours never seen.
A situation never met is trusted when each of its parts is familiar, and what
it predicts will hurt is never tried (fear by analogy). features=False keeps the
9b-D encoding (one label per kind of thing) as the control."""
from __future__ import annotations

from collections import deque
from dataclasses import dataclass

import numpy as np

from Core.config import setting
from Executive_Drive.WorldModel.cognitive_map import Cell

HIDDEN = setting("ALPHA_FWD_HIDDEN", 32, "Hidden units in the learned forward model.")
ETA = setting("ALPHA_FWD_ETA", 0.2, "Learning rate of the forward model (0.5 diverged in testing).")
HELDOUT = setting("ALPHA_FWD_HELDOUT", 0.1, "Share of experience the forward model never trains on (judges sleep).")
ERROR_RATE = setting("ALPHA_FWD_ERROR_RATE", 0.5, "How fast the felt uncertainty of a situation follows its errors.")
SLEEP_EPOCHS = setting("ALPHA_FWD_SLEEP_EPOCHS", 1.0,
                      "Passes over its experience the forward model replays between episodes.")
SLEEP_BATCH = setting("ALPHA_FWD_SLEEP_BATCH", 64, "Experiences replayed per learning step in sleep.")
SLEEP_S = setting("ALPHA_FWD_SLEEP_S", 120.0,
                  "Safety cap in seconds on one sleep (sleep is sized by passes, not time, so runs repeat).")
RESET_ERRORS = setting("ALPHA_FWD_RESET_ERRORS", 2,
                       "Confident predictions that fail within the window and mean the world changed.")
RESET_WINDOW = setting("ALPHA_FWD_RESET_WINDOW", 20, "Recent predictions the world-changed alarm looks at.")
RESET_LEVEL = setting("ALPHA_FWD_RESET_LEVEL", 0.5, "Uncertainty every situation is reset to when the world changed.")
CONFIDENT = setting("ALPHA_FWD_CURIOSITY", 0.25,
                    "Uncertainty above which an outcome is unknown: curiosity tries it, plans do not rely on it.")
CAUTION = setting("ALPHA_FWD_CAUTION", 0.45,
                  "Predicted chance of hurt at which an untried action is never tried or planned (fear by analogy).")
PAIN_REHEARSAL = setting("ALPHA_FWD_PAIN_REHEARSAL", 50,
                         "Most interleaved rehearsal steps for harmful events, at the time and in each sleep.")
PAIN_LEARNED = setting("ALPHA_FWD_PAIN_LEARNED", 0.9, "Predicted hurt at which pain rehearsal stops.")

CELLS = ["unseen", "empty", "wall", "floor", "goal", "key", "ball", "box", "lava",
         "door:open", "door:closed", "door:locked"]
CARRIED = ["nothing", "key", "ball", "box"]
TURNS = ["left", "none", "right"]
ACTIONS = ["left", "right", "forward", "pickup", "toggle"]
_OUT = 1 + len(TURNS) + len(CELLS) + len(CARRIED) + 1      # move, turn, cell, carried, hurt
_IN = _OUT          # cell + carried + a bias + zero padding: the net needs input at least as wide as output
_FLOOR = Cell("empty")
# what a thing is made of (features=True). No colour and no state are silence
# (all zeros), not a shared "none" unit: that unit made a wall and the empty
# floor share most of their input, and forward-into-a-wall drifted to "you move".
KINDS = ["unseen", "empty", "wall", "floor", "goal", "key", "ball", "box", "lava", "door"]
COLOURS = ["red", "green", "blue", "purple", "yellow", "grey"]
STATES = ["open", "closed", "locked"]
_F_IN = len(KINDS) + len(COLOURS) + len(STATES) + len(CARRIED) + 2        # + same colour, bias
_F_OUT = 1 + len(TURNS) + len(KINDS) + len(STATES) + len(CARRIED) + 1     # move, turn, kind, state, carried, hurt


def category(cell) -> str:
    if cell is None:
        return "unseen"
    name = f"door:{cell.state}" if cell.kind == "door" else cell.kind
    return name if name in CELLS else "unseen"


def carried(cell) -> str:
    return cell.kind if cell is not None and cell.kind in CARRIED else "nothing"


def parts(cell, carrying) -> tuple:
    """What a situation is made of: kind, colour, state, what is carried, same colour."""
    if cell is None:
        return ("unseen", "", "", carried(carrying), False)
    kind = cell.kind if cell.kind in KINDS else "unseen"
    colour = cell.colour if cell.colour in COLOURS else ""
    state = cell.state if cell.state in STATES else ""
    same = carrying is not None and colour != "" and carrying.colour == colour
    return (kind, colour, state, carried(carrying), same)


def _onehot(i: int, n: int) -> np.ndarray:
    v = np.zeros(n, dtype=np.float32)
    v[i] = 1.0
    return v


def _code(value: str, names: list) -> np.ndarray:
    """One-hot over names; all zeros for a value that is absent ("")."""
    return _onehot(names.index(value), len(names)) if value in names else np.zeros(len(names), dtype=np.float32)


@dataclass(frozen=True)
class Prediction:
    move: float          # how sure it is that you will move
    turn: str            # left, none or right
    cell: str            # the category the thing in front will have
    carrying: str        # what you will carry
    hurt: float          # how sure it is that this will hurt


class ForwardModel:
    def __init__(self, hidden: int = HIDDEN, eta: float = ETA, heldout: float = HELDOUT, plastic: bool = True,
                 features: bool = True):
        self.plastic = plastic              # False: the ablation; the network's weights never change
        self.features = features            # False: the 9b-D control, one label per kind of thing
        from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory, V2_PROFILE
        n_in, n_out = (max(_F_IN, _F_OUT), _F_OUT) if features else (_IN, _OUT)
        # the v2 organ: grid states need none of v3's conversation machinery
        # (history, topics, episodic mixture, standardising)
        self.nets = {a: PredictiveCodingMemory(sizes=[n_in, hidden, n_out],
                                               **{**V2_PROFILE, "eta": eta}, delta=False, center=False,
                                               heldout_frac=heldout, device="cpu") for a in ACTIONS}
        self.errors: dict[tuple, float] = {}
        self.part_errors: dict[tuple, float] = {}       # (action, slot, value): how well each part is known
        self.pain: set = set()
        self._harms: dict[str, list] = {a: [] for a in ACTIONS}      # (x, y) of each harmful event, per action
        self.resets = 0
        self._alarms: deque = deque(maxlen=int(RESET_WINDOW))
        self._cache: dict[tuple, Prediction] = {}
        self._right = self._seen = 0

    def _x(self, cell, carrying) -> np.ndarray:
        if not self.features:
            return np.concatenate([_onehot(CELLS.index(category(cell)), len(CELLS)),
                                   _onehot(CARRIED.index(carried(carrying)), len(CARRIED)),
                                   _onehot(0, _IN - len(CELLS) - len(CARRIED))])   # one bias, zero padding
        kind, colour, state, carry, same = parts(cell, carrying)
        return np.concatenate([_onehot(KINDS.index(kind), len(KINDS)), _code(colour, COLOURS),
                               _code(state, STATES), _onehot(CARRIED.index(carry), len(CARRIED)),
                               [1.0 if same else 0.0, 1.0],                       # same colour, bias
                               np.zeros(max(0, _F_OUT - _F_IN))]).astype(np.float32)

    def _y(self, moved, turned, cell_after, carrying_after, hurt) -> np.ndarray:
        if self.features:
            kind, _, state, _, _ = parts(cell_after, None)
            cell = [_onehot(KINDS.index(kind), len(KINDS)), _code(state, STATES)]
        else:
            cell = [_onehot(CELLS.index(category(cell_after)), len(CELLS))]
        return np.concatenate([[1.0 if moved else 0.0], _onehot(TURNS.index(turned), len(TURNS)), *cell,
                               _onehot(CARRIED.index(carried(carrying_after)), len(CARRIED)),
                               [1.0 if hurt else 0.0]]).astype(np.float32)

    def _key(self, cell, carrying, action) -> tuple:
        situation = parts(cell, carrying) if self.features else (category(cell), carried(carrying))
        return (*situation, action)

    def _cell_out(self, p) -> tuple[str, int]:
        """The predicted category of the thing in front, and where the carried slot starts."""
        t = 1 + len(TURNS)
        if not self.features:
            return CELLS[int(np.argmax(p[t:t + len(CELLS)]))], t + len(CELLS)
        s = t + len(KINDS)
        kind, state = KINDS[int(np.argmax(p[t:s]))], STATES[int(np.argmax(p[s:s + len(STATES)]))]
        return (f"door:{state}" if kind == "door" else kind), s + len(STATES)

    def predict(self, cell, carrying, action) -> Prediction:
        key = self._key(cell, carrying, action)
        if key not in self._cache:
            p = self.nets[action].predict(self._x(cell, carrying))
            name, c = self._cell_out(p)
            self._cache[key] = Prediction(float(p[0]), TURNS[int(np.argmax(p[1:1 + len(TURNS)]))], name,
                                          CARRIED[int(np.argmax(p[c:c + len(CARRIED)]))], float(p[-1]))
        return self._cache[key]

    def learn(self, cell, carrying, action, moved, cell_after, carrying_after,
              turned: str = "none", hurt: bool = False) -> bool:
        """Predict, compare, learn. Returns whether the prediction was right."""
        p = self.predict(cell, carrying, action)
        right = ((p.move >= 0.5) == bool(moved) and p.turn == turned and p.cell == category(cell_after)
                 and p.carrying == carried(carrying_after) and (p.hurt >= 0.5) == bool(hurt))
        key = self._key(cell, carrying, action)
        if hurt:
            self.pain.add(key)                          # once is enough
        old = self.errors.get(key, 1.0)
        miss = 0.0 if right else 1.0
        self.errors[key] = old + ERROR_RATE * (miss - old)
        if self.features:
            for slot, value in enumerate(key[:-1]):
                pk = (action, slot, value)
                was = self.part_errors.get(pk, 1.0)
                self.part_errors[pk] = was + ERROR_RATE * (miss - was)
        self._alarms.append(old <= CONFIDENT and not right)       # sure, and wrong (only what it has met)
        if sum(self._alarms) >= RESET_ERRORS:                     # the world changed
            for table in (self.errors, self.part_errors):
                for k in table:
                    table[k] = max(table[k], RESET_LEVEL)
            self._alarms.clear()
            self.resets += 1
        if self.plastic:
            net, x, y = self.nets[action], self._x(cell, carrying), self._y(moved, turned, cell_after, carrying_after, hurt)
            net.learn(x, y)
            if hurt and not net._buf_h[-1]:              # never a held-out one
                self._harms[action].append((x, y))
                self._rehearse(action)
        self._cache.clear()
        self._seen += 1
        self._right += right
        return right

    def _rehearse(self, action: str) -> None:
        """Replay the harms of this action, each step mixed with a sample of
        ordinary experience, until the network predicts every one of them."""
        net, harms = self.nets[action], self._harms[action]
        train = [i for i, h in enumerate(net._buf_h) if not h]
        rng = np.random.default_rng(len(train))
        for _ in range(int(PAIN_REHEARSAL)):
            if all(net.predict(x)[-1] >= PAIN_LEARNED for x, _ in harms):
                break
            pick = rng.choice(train, size=min(int(SLEEP_BATCH), len(train)), replace=False) if train else []
            net.learn_batch([x for x, _ in harms] + [net._buf_c[i] for i in pick],
                            [y for _, y in harms] + [net._buf_t[i] for i in pick])

    def uncertainty(self, cell, carrying, action, exact: bool = False) -> float:
        """The running error of this situation; one never met is as uncertain as
        its least familiar part (with features), or wholly unknown (without, or
        when only what was actually met counts: exact)."""
        key = self._key(cell, carrying, action)
        if key in self.errors:
            return self.errors[key]
        if exact or not self.features:
            return 1.0
        return max(self.part_errors.get((action, slot, value), 1.0) for slot, value in enumerate(key[:-1]))

    def known(self, cell, carrying, action, exact: bool = False) -> Prediction | None:
        """A confident prediction: for this carried thing, else from experience
        with empty hands (moving and turning do not depend on what you hold).
        exact: only from situations actually met, never by analogy."""
        for carry in ((carrying, None) if carrying is not None else (None,)):
            if self.uncertainty(cell, carry, action, exact) <= CONFIDENT:
                return self.predict(cell, carry, action)
        return None

    def hurts(self, cell, carrying, action) -> bool:
        """It hurt before (pain memory), or, with features, it was never tried
        and looks like what hurt (fear by analogy: predicted hurt at or above
        ALPHA_FWD_CAUTION). What was tried and did not hurt is not feared."""
        if any(self._key(cell, c, action) in self.pain for c in (carrying, None)):
            return True
        return (self.features and self.plastic and self._key(cell, carrying, action) not in self.errors
                and self.predict(cell, carrying, action).hurt >= CAUTION)

    def motor(self, carrying=None) -> dict | None:
        """Which action turns left, turns right and steps forward, as learned
        facing open floor; None until all three are known."""
        key = ("motor", carried(carrying))
        if key not in self._cache:
            self._cache[key] = self._motor(carrying)
        return self._cache[key]

    def _motor(self, carrying) -> dict | None:
        roles: dict[str, str] = {}
        for a in ACTIONS:
            p = self.known(_FLOOR, carrying, a)
            if p is None:
                continue
            role = "forward" if p.move >= 0.5 else {"left": "left", "right": "right"}.get(p.turn)
            if role:
                roles.setdefault(role, a)
        return roles if len(roles) == 3 else None

    def can_enter(self, cell, carrying=None) -> bool:
        key = ("enter", *self._key(cell, carrying, ""))
        if key not in self._cache:
            self._cache[key] = self._can_enter(cell, carrying)
        return self._cache[key]

    def _can_enter(self, cell, carrying) -> bool:
        m = self.motor(carrying)
        if cell is None or m is None or self.hurts(cell, carrying, m["forward"]):
            return False
        p = self.known(cell, carrying, m["forward"])
        return p is not None and p.move >= 0.5 and p.hurt < 0.5

    def use_action(self, cell, carrying, exact: bool = False) -> str | None:
        """The action it confidently predicts will change the thing in front or
        what you carry without moving you (open a door, pick up a key)."""
        for a in ACTIONS:
            if self.hurts(cell, carrying, a) or self.uncertainty(cell, carrying, a, exact) > CONFIDENT:
                continue
            p = self.predict(cell, carrying, a)
            if p.move < 0.5 and (p.cell != category(cell) or p.carrying != carried(carrying)):
                return a
        return None

    def sleep(self) -> dict:
        """Replay the day; rolled back by the network if held-out predictions got worse."""
        if not self.plastic:
            return {"rolled_back": False, "per_action": {}}
        stats = {a: net.replay(epochs=SLEEP_EPOCHS, batch=int(SLEEP_BATCH), budget_s=SLEEP_S / len(self.nets))
                 for a, net in self.nets.items()}
        for a in ACTIONS:
            if self._harms[a]:
                self._rehearse(a)
        self._cache.clear()
        return {"rolled_back": any(st["rolled_back"] for st in stats.values()), "per_action": stats}

    def take_accuracy(self) -> float | None:
        """Share of right predictions since the last call (None if none were made)."""
        acc = self._right / self._seen if self._seen else None
        self._right = self._seen = 0
        return acc
