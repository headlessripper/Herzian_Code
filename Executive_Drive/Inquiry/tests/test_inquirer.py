import json

from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.Reading import Grounder
from Memory_Drive.Reading.web import FixtureSearcher
from Executive_Drive.Inquiry import EgressPolicy, Inquirer, InquiryQueue


class Cortex:
    def __init__(self, query="tidal locking moon", follow=None, facts=None):
        self.query, self.follow = query, follow or []
        self.facts = facts if facts is not None else ["The Moon is tidally locked to Earth."]

    def ask(self, prompt, system=None, **kw):
        return self.query

    def json(self, prompt, system=None, **kw):
        if "<passage>" in prompt:
            return {"concepts": ["tidal locking", "moon"], "facts": self.facts}
        return {"questions": self.follow}


def _setup(tmp_path, cortex, pages=None, on=True):
    fx = tmp_path / "fx.json"
    fx.write_text(json.dumps({"pages": pages if pages is not None else [
        {"title": "Tidal locking", "keywords": ["tidal"], "text": "The Moon is tidally locked."}]}),
        encoding="utf-8")
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    pol = EgressPolicy(str(tmp_path / "web.json"))
    pol.set_enabled(on)
    q = InquiryQueue(str(tmp_path / "q.sqlite"), enabled=pol.is_enabled)
    inq = Inquirer(cortex, FixtureSearcher(str(fx)), Grounder(cortex, mem), pol, q)
    return mem, pol, q, inq


def test_learns_from_the_first_result_and_queues_follow_ups(tmp_path):
    mem, pol, q, inq = _setup(tmp_path, Cortex(follow=["Is Mercury tidally locked?"]))
    q.curious("tidal locking", now=0)
    seen = []
    r = inq.resolve(q.next_due(0), now=0, on_query=seen.append)
    assert r["status"] == "learned" and r["title"] == "Tidal locking" and seen == ["tidal locking moon"]
    obs = [(o.content, o.source, o.origin) for o in mem.storage.all_observations()]
    assert obs == [("The Moon is tidally locked to Earth.", "web", "Tidal locking")]
    nxt = q.next_due(0)
    assert (nxt.origin, nxt.depth, nxt.question) == ("follow_up", 1, "Is Mercury tidally locked?")
    mem.close()


def test_follow_ups_stop_at_max_depth(tmp_path):
    from Executive_Drive.Inquiry.inquirer import MAX_DEPTH
    mem, pol, q, inq = _setup(tmp_path, Cortex(follow=["deeper?"]))
    q.add("tidal", "What is tidal locking?", "follow_up", depth=MAX_DEPTH, now=0)
    assert inq.resolve(q.next_due(0), now=0)["followups"] == []
    mem.close()


def test_off_rate_limited_and_private(tmp_path):
    mem, pol, q, inq = _setup(tmp_path, Cortex(query="Enugu beekeeping"))
    q.curious("beekeeping", now=0)
    item = q.next_due(0)
    pol.set_enabled(False)
    assert inq.resolve(item, now=0)["status"] == "off"
    pol.set_enabled(True)
    r = inq.resolve(item, private_terms={"enugu"}, now=0)
    assert r["status"] == "private" and q.next_due(0) is None      # dropped
    pol.max_per_hour = 0
    q.curious("tides", now=0)
    assert inq.resolve(q.next_due(0), now=0)["status"] == "rate_limited"
    mem.close()


def test_no_results_and_errors(tmp_path):
    mem, pol, q, inq = _setup(tmp_path, Cortex(query="nothing matches"))
    q.curious("void", now=0)
    assert inq.resolve(q.next_due(0), now=0)["status"] == "no_results"

    class Broken:
        def search(self, query, limit):
            raise ConnectionError("offline")

    inq.searcher = Broken()
    q.curious("tides", now=0)
    item = q.next_due(0)
    assert inq.resolve(item, now=0)["status"] == "error"
    assert q.next_due(0) is None and q.next_due(10_000).id == item.id   # retried later
    mem.close()


def test_query_is_cleaned_and_falls_back_to_the_subject():
    from Executive_Drive.Inquiry.inquirer import _clean_query
    assert _clean_query('Query: "tidal locking"\nextra', "x") == "tidal locking"
    assert _clean_query("", "moon") == "moon"
