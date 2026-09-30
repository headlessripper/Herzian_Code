"""Phase 8b wiring: the Brain looks things up in idle moments."""
import threading
from types import SimpleNamespace

from Core import Alpha
from Executive_Drive.Inquiry import Inquiry


class Queue:
    def __init__(self, item):
        self.item = item

    def next_due(self, now):
        item, self.item = self.item, None
        return item


class Inquirer:
    def __init__(self, result):
        self.result, self.calls = result, []

    def resolve(self, inq, terms, now=None, on_query=None):
        self.calls.append(inq)
        if on_query:
            on_query(self.result.get("query", "q"))
        return self.result


def _brain(item, result, enabled=True):
    b = Alpha.Brain.__new__(Alpha.Brain)
    b.mind_lock = threading.RLock()
    b.lookup_policy = SimpleNamespace(enabled=enabled)
    b.inquiry_queue = Queue(item)
    b.inquirer = Inquirer(result)
    b.user_model = None
    b.reading = SimpleNamespace(read=lambda n: {"passages": n, "facts": 0, "failed": 0, "items_done": []})
    b.background, b.workspace, b._last_share = False, None, 0.0
    return b


ITEM = Inquiry(1, "tides", "What causes tides?", "curiosity", 0, 0)
LEARNED = {"status": "learned", "query": "tides", "title": "Tide", "facts": ["x"], "followups": []}


def test_idle_prefers_a_due_lookup_over_reading():
    b = _brain(ITEM, LEARNED)
    assert b.idle_once(now=0)["lookup"]["status"] == "learned"
    assert "read" in b.idle_once(now=0)              # queue empty now: reads instead


def test_idle_skips_lookups_when_web_learning_is_off():
    b = _brain(ITEM, LEARNED, enabled=False)
    assert "lookup" not in b.idle_once(now=0) and b.inquirer.calls == []


def test_ablated_lookup_builds_nothing():
    b = Alpha.Brain.__new__(Alpha.Brain)
    b.ablate, b.mind, b.workspace = frozenset({"lookup"}), SimpleNamespace(memory=object()), None
    b._init_inquiry()
    assert b.inquirer is None and b.inquiry_queue is None and "lookup" in Alpha.ABLATABLE


def test_share_is_rate_limited():
    said = []
    b = _brain(ITEM, LEARNED)
    b.background, b.suspended, b.processing = True, False, False
    b.workspace = SimpleNamespace(self_initiate=lambda seed: "I looked up tides.")
    b.say = said.append
    b._share_lookup(ITEM, LEARNED, now=10_000)
    b._share_lookup(ITEM, LEARNED, now=10_001)
    assert said == ["I looked up tides."]
