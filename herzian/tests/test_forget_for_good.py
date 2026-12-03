"""Forget on the Memory canvas erases: a concept with the memories only about it, a lesson with its versions,
an episode, a project memory. Nothing comes back after a reload."""
from Memory_Drive.GraphMemory import GraphMemory
from herzian.organs.memory import Episode, EpisodeStore
from herzian.organs.plasticity import LessonStore


def test_a_forgotten_concept_is_gone_with_the_memories_only_about_it(tmp_path):
    db = str(tmp_path / "m.sqlite")
    mem = GraphMemory(db)
    mem.remember("Nate likes tea", mentions=["tea"])
    mem.remember("Nate drinks tea with honey", mentions=["tea", "honey"])
    tea = next(n for n, d in mem.graph.nodes(data=True) if d["name"] == "tea")
    assert mem.forget_concept(tea) == 1
    again = GraphMemory(db)                                  # from disk: nothing came back
    names = {d["name"] for _, d in again.graph.nodes(data=True)}
    texts = [o.content for o in again.storage.observations_with_meta()]
    assert "tea" not in names and "honey" in names
    assert texts == ["Nate drinks tea with honey"]


def test_a_forgotten_lesson_and_episode_are_erased(tmp_path):
    ls = LessonStore(str(tmp_path / "lessons.json"))
    l = ls.add_provisional({"rule": "run the tests first", "mistake": "skipped tests"}, "python", {"episode": "e1"})
    ls.rollback(l.id)                                        # several versions on disk
    assert ls.purge(l.id) >= 2
    assert not [v for v in LessonStore(str(tmp_path / "lessons.json")).versions if v.id == l.id]

    eps = EpisodeStore(str(tmp_path / "eps.json"), embedder=lambda t: [0.0])
    eps.add(Episode("e1", "fix the parser", "repo", [], {}, [], [], "clean", {}, "2026-12-03"))
    eps.forget("e1")
    assert EpisodeStore(str(tmp_path / "eps.json"), embedder=lambda t: [0.0]).episodes == []
    for store in (eps, ls):
        try:
            (store.forget if store is eps else store.purge)("missing")
            raise AssertionError("expected KeyError")
        except KeyError:
            pass
