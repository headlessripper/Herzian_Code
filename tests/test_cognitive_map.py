"""The cognitive map (Phase 9b): path integration, an allocentric map, routes."""
import random

import pytest

from Executive_Drive.WorldModel.cognitive_map import Cell, CognitiveMap, Target

_CELLS = {"#": Cell("wall"), ".": Cell("empty"), "K": Cell("key", "yellow"),
          "G": Cell("goal", "green"), "D": Cell("door", "yellow", "locked"),
          "/": Cell("door", "yellow", "open")}


def _map(rows, pos, d):
    """A map from ASCII rows, north up; a space is unknown."""
    m = CognitiveMap()
    for y, line in enumerate(rows):
        for x, ch in enumerate(line):
            if ch != " ":
                m.cells[(x, y)] = _CELLS[ch]
    m.pos, m.dir = pos, d
    return m


def test_route_is_the_shortest_way_to_face_a_thing():
    m = _map(["#####", "#...#", "#..K#", "#####"], pos=(1, 1), d=0)
    assert m.route(Target("key", (3, 2))) == ["forward", "forward", "right"]


def test_route_steps_onto_the_goal():
    m = _map(["#####", "#..G#", "#####"], pos=(1, 1), d=0)
    assert m.route(Target("goal", (3, 1))) == ["forward", "forward"]


def test_already_facing_is_an_empty_route_and_walled_off_is_none():
    assert _map(["####", "#.K#", "####"], pos=(1, 1), d=0).route(Target("key", (2, 1))) == []
    assert _map(["#####", "#.#K#", "#####"], pos=(1, 1), d=0).route(Target("key", (3, 1))) is None


def test_a_locked_door_blocks_and_an_open_one_does_not():
    assert _map(["#####", "#.DG#", "#####"], pos=(1, 1), d=0).route(Target("goal", (3, 1))) is None
    assert _map(["#####", "#./G#", "#####"], pos=(1, 1), d=0).route(Target("goal", (3, 1))) == ["forward", "forward"]


def test_frontier_is_unknown_space_next_to_known_open_floor():
    m = _map(["###", "#..", "###"], pos=(1, 1), d=0)
    assert m.frontier() == {(3, 1)}
    assert Target("frontier", (3, 1)) in m.targets()


def test_open_doors_are_not_targets():
    m = _map(["#####", "#./D#", "#####"], pos=(1, 1), d=0)
    assert [t.kind for t in m.targets() if t.kind == "door"] == ["door"]
    assert all(t.pos != (2, 1) for t in m.targets())


def test_render_marks_you_and_the_unknown():
    m = _map(["###", "#. ", "###"], pos=(1, 1), d=0)
    text = m.render()
    assert ">" in text and "?" in text and "#" in text


class _Nothing:
    @staticmethod
    def can_enter(cell, carrying=None):
        return False

    @staticmethod
    def motor(carrying=None):
        return {"left": "left", "right": "right", "forward": "forward"}


def test_physics_decide_what_routes_may_enter():
    from Executive_Drive.WorldModel.cognitive_map import InnatePhysics
    m = _map(["#####", "#..G#", "#####"], pos=(1, 1), d=0)
    assert isinstance(m.physics, InnatePhysics)
    m.physics = _Nothing()
    assert m.route(Target("goal", (3, 1))) is None
    assert m.frontier() == set() or all(abs(p[0] - 1) + abs(p[1] - 1) == 1 for p in m.frontier())


def test_an_outside_movement_fact_overrides_the_rule():
    class V:
        cells = tuple(tuple(Cell("empty") for _ in range(7)) for _ in range(7))
        direction, carrying = 0, None
    m = CognitiveMap(physics=_Nothing())
    m.observe(V())
    m.note_action("forward")
    m.observe(V(), moved=True)
    assert m.pos == (1, 0)
    m.note_action("forward")
    m.observe(V(), moved=False)
    assert m.pos == (1, 0)
