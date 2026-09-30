import json
import threading
from types import SimpleNamespace

from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.Reading import Grounder
from Memory_Drive.Reading.web import FixtureSearcher
from Executive_Drive.Inquiry import EgressPolicy, Inquirer, InquiryQueue
from Executive_Drive.Inquiry.inquirer import CURRICULUM_DEPTH


class Cortex:
    def ask(self, prompt, system=None, **kw):
        return "tidal locking"

    def json(self, prompt, system=None, **kw):
        if "<passage>" in prompt:
            return {"concepts": ["tides"], "facts": ["The Moon is tidally locked."]}
        return {"questions": ["Is Mercury tidally locked?"]}


def _setup(tmp_path):
    fx = tmp_path / "fx.json"
    fx.write_text(json.dumps({"pages": [{"title": "Tidal locking", "keywords": ["tidal"],
                                         "text": "The Moon is tidally locked."}]}), encoding="utf-8")
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    pol = EgressPolicy(str(tmp_path / "web.json"))
    q = InquiryQueue(str(tmp_path / "q.sqlite"))
    return mem, q, Inquirer(Cortex(), FixtureSearcher(str(fx)), Grounder(Cortex(), mem), pol, q)


def test_curriculum_follow_ups_keep_origin_and_stop_at_their_depth(tmp_path):
    mem, q, inq = _setup(tmp_path)
    q.add("Tidal locking", "What is Tidal locking?", "curriculum", now=0)
    r = inq.resolve(q.next_due(0), now=0)
    nxt = q.next_due(0)
    assert r["followups"] and (nxt.origin, nxt.depth) == ("curriculum", 1)
    assert CURRICULUM_DEPTH == 1
    assert inq.resolve(nxt, now=0)["followups"] == []            # depth 1: no deeper
    mem.close()


def test_brain_lookup_result_names_its_subject_and_origin():
    from Core import Alpha
    from Executive_Drive.Inquiry import Inquiry
    item = Inquiry(1, "Tides", "What is Tides?", "curriculum", 0, 0)
    b = Alpha.Brain.__new__(Alpha.Brain)
    b.mind_lock = threading.RLock()
    b.lookup_policy = SimpleNamespace(enabled=True)
    b.inquiry_queue = SimpleNamespace(next_due=lambda now: item)
    b.inquirer = SimpleNamespace(resolve=lambda inq, terms, now=None, on_query=None:
                                 {"status": "no_results", "query": "tides", "facts": []})
    b.user_model = None
    r = b._inquire(now=0)
    assert (r["subject"], r["origin"]) == ("Tides", "curriculum")
