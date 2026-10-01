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
        model.learn(cell, carrying, a, moved, after, carried)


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
