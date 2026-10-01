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


@pytest.mark.parametrize("name", ["empty", "doorkey", "multiroom"])
def test_path_integration_matches_the_true_position_and_grid(name):
    pytest.importorskip("minigrid")
    from ProvingGround.embodied.grid import ACTIONS, ENVS, GridEnv
    env, rng = GridEnv(ENVS[name], seed=0), random.Random(1)
    for ep in range(3):
        view = env.reset(ep)
        u = env.env.unwrapped
        start = tuple(int(v) for v in u.agent_pos)
        m = CognitiveMap()
        m.observe(view)
        for _ in range(80):
            a = rng.choice(ACTIONS)
            m.note_action(a)
            view, _, done = env.step(a)
            if done:
                break
            m.observe(view)
            ax, ay = (int(v) for v in u.agent_pos)
            assert m.pos == (ax - start[0], ay - start[1])
            for (x, y), cell in m.cells.items():
                wx, wy = x + start[0], y + start[1]
                if (x, y) == m.pos or not (0 <= wx < u.width and 0 <= wy < u.height):
                    continue
                true = u.grid.get(wx, wy)
                assert cell.kind == ("empty" if true is None else true.type)
                if cell.kind == "door":
                    assert cell.state == ("locked" if true.is_locked else "open" if true.is_open else "closed")
    env.close()


def test_following_frontiers_explores_until_the_goal_is_found():
    pytest.importorskip("minigrid")
    from ProvingGround.embodied.grid import ENVS, GridEnv
    env = GridEnv(ENVS["empty"], seed=0)
    for ep in range(3):
        m = CognitiveMap()
        m.observe(env.reset(ep))
        steps = 0
        while not any(c.kind == "goal" for c in m.cells.values()):
            target, route = m.nearest("frontier")
            for a in route or ["left"]:
                m.note_action(a)
                view, _, done = env.step(a)
                m.observe(view)
                steps += 1
            assert steps < env.max_steps
    env.close()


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
