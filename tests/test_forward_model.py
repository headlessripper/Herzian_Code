import random

import pytest

from Executive_Drive.WorldModel.cognitive_map import Cell
from Executive_Drive.WorldModel.forward_model import ForwardModel, category

EMPTY, WALL, KEY = Cell("empty"), Cell("wall"), Cell("key", "yellow")
LOCKED, CLOSED, OPEN = Cell("door", "yellow", "locked"), Cell("door", "yellow", "closed"), Cell("door", "yellow", "open")


def _world(cell, carrying, action):
    """The true physics, for training the model in isolation."""
    if action == "forward":
        return category(cell) in ("empty", "floor", "goal", "door:open"), cell, carrying
    if action == "pickup" and cell.kind == "key" and carrying is None:
        return False, EMPTY, cell
    if action == "toggle" and cell.kind == "door":
        if cell.state == "open":
            return False, Cell("door", cell.colour, "closed"), carrying
        if cell.state == "closed" or (carrying is not None and carrying.kind == "key"):
            return False, Cell("door", cell.colour, "open"), carrying
    return False, cell, carrying


def _train(model, steps=1500, seed=0):
    rng = random.Random(seed)
    for _ in range(steps):
        cell = rng.choice([EMPTY, WALL, KEY, LOCKED, CLOSED, OPEN])
        # never facing a key while holding one: these worlds have one key, and that
        # conjunction (pickup does nothing) is the one a per-action net confuses
        carrying = None if cell is KEY else rng.choice([None, KEY])
        a = rng.choice(["left", "right", "forward", "pickup", "toggle"])
        moved, after, carried = _world(cell, carrying, a)
        model.learn(cell, carrying, a, moved, after, carried,
                    turned=a if a in ("left", "right") else "none")


def test_it_learns_what_blocks_and_how_to_use_things():
    m = ForwardModel()
    assert m.uncertainty(EMPTY, None, "forward") == 1.0       # nothing known yet
    _train(m)
    assert m.can_enter(EMPTY) and m.can_enter(OPEN)
    assert not m.can_enter(WALL) and not m.can_enter(LOCKED, None)
    assert m.use_action(CLOSED, None) == "toggle"
    assert m.use_action(LOCKED, KEY) == "toggle"
    assert m.use_action(KEY, None) == "pickup"
    assert m.use_action(WALL, None) is None
    assert m.uncertainty(EMPTY, None, "forward") < 0.25


def test_accuracy_is_reported_and_reset():
    m = ForwardModel()
    _train(m, steps=300)
    acc = m.take_accuracy()
    assert acc is not None and 0.0 <= acc <= 1.0
    assert m.take_accuracy() is None


def test_sleep_runs_and_keeps_the_model_working():
    m = ForwardModel()
    _train(m, steps=1500)
    stats = m.sleep()
    assert "rolled_back" in stats
    assert m.can_enter(EMPTY) and not m.can_enter(WALL)


SHUFFLED = {"left": "forward", "right": "turn_left", "forward": "turn_right", "pickup": "use", "toggle": "pickup"}
LAVA = Cell("lava")


def _world2(cell, carrying, action, motor):
    """True physics with a motor map: returns moved, turned, after, carried, hurt."""
    effect = motor[action]
    if effect in ("turn_left", "turn_right"):
        return False, "left" if effect == "turn_left" else "right", cell, carrying, False
    if effect == "forward":
        moved = category(cell) in ("empty", "goal", "door:open", "lava")
        return moved, "none", cell, carrying, cell is LAVA
    moved, after, carried = _world(cell, carrying, "pickup" if effect == "pickup" else "toggle")[:3]
    return False, "none", after, carried, False


def test_it_finds_remapped_actions_and_plans_with_them():
    m = ForwardModel()
    rng = random.Random(1)
    for _ in range(2500):
        cell = rng.choice([EMPTY, WALL, KEY, CLOSED])
        carrying = None
        a = rng.choice(list(SHUFFLED))
        moved, turned, after, carried, hurt = _world2(cell, carrying, a, SHUFFLED)
        m.learn(cell, carrying, a, moved, after, carried, turned=turned, hurt=hurt)
    assert m.motor() == {"forward": "left", "left": "right", "right": "forward"}
    assert m.can_enter(EMPTY) and not m.can_enter(WALL)
    assert m.use_action(CLOSED, None) == "pickup"            # the shuffled 'use'


def test_one_touch_of_pain_is_enough():
    m = ForwardModel()
    _train(m)
    assert m.can_enter(EMPTY)
    m.learn(LAVA, None, "forward", True, LAVA, None, hurt=True)
    assert ("lava", "nothing", "forward") in m.pain
    assert not m.can_enter(LAVA)


def test_when_sure_predictions_fail_everything_becomes_uncertain_again():
    m = ForwardModel()
    _train(m)
    assert m.uncertainty(WALL, None, "pickup") <= 0.25
    before = m.resets
    for cell in (EMPTY, OPEN):                                # 'forward' suddenly turns you
        m.learn(cell, None, "forward", False, cell, None, turned="left")
    assert m.resets == before + 1
    assert m.uncertainty(WALL, None, "pickup") >= 0.5        # untouched, yet no longer trusted


def test_a_frozen_model_keeps_its_bookkeeping_but_never_learns():
    m = ForwardModel(plastic=False)
    before = [w.clone() for net in m.nets.values() for w in net.W[1:]]
    _train(m, steps=300)
    m.sleep()
    after = [w for net in m.nets.values() for w in net.W[1:]]
    assert all((a == b).all() for a, b in zip(before, after))
    assert m.errors and not m.can_enter(EMPTY)                 # it tallies, but it never learns to move
