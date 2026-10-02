"""Phase 8a wiring: the Brain reads in sleep and on quiet idle moments."""
import threading
from types import SimpleNamespace

from Core import Alpha
from Core.paths import library_dir


def test_library_dir_is_redirectable(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHA_LIBRARY_DIR", str(tmp_path / "lib"))
    assert library_dir() == str(tmp_path / "lib") and (tmp_path / "lib").is_dir()


def test_read_pass_runs_before_hierarchy():
    p = Alpha.CONSOLIDATION_PASSES
    assert p.index("read") < p.index("hierarchy")
    assert "reading" in Alpha.ABLATABLE


class SpyOrgan:
    def __init__(self):
        self.calls = []

    def read(self, n):
        self.calls.append(n)
        return {"passages": n, "facts": 0, "failed": 0, "items_done": []}


def _brain_with(organ):
    b = Alpha.Brain.__new__(Alpha.Brain)
    b.reading, b.mind_lock, b.mind = organ, threading.RLock(), None
    return b


def test_idle_reads_the_idle_budget():
    organ = SpyOrgan()
    _brain_with(organ)._read_idle()
    assert organ.calls == [Alpha.READ_PER_IDLE]


def test_idle_without_an_organ_is_a_no_op():
    assert _brain_with(None)._read_idle() is None


def test_sleep_reads_the_sleep_budget_and_can_skip_it():
    organ = SpyOrgan()
    b = _brain_with(organ)
    b.mind = SimpleNamespace(memory=SimpleNamespace(checkpoint=lambda: None))
    skip_rest = set(Alpha.CONSOLIDATION_PASSES) - {"read"}
    stats = b.consolidate_once(skip=skip_rest)
    assert organ.calls == [Alpha.READ_PER_SLEEP] and stats["read"]["passages"] == Alpha.READ_PER_SLEEP
    b.consolidate_once(skip=set(Alpha.CONSOLIDATION_PASSES))
    assert organ.calls == [Alpha.READ_PER_SLEEP]


def test_ablated_reading_builds_no_organ():
    b = Alpha.Brain.__new__(Alpha.Brain)
    b.ablate, b.mind = frozenset({"reading"}), SimpleNamespace(memory=object())
    b._init_reading()
    assert b.reading is None


class CaptureLLM:
    def __init__(self):
        self.systems = []

    def ask(self, prompt, system=None, max_tokens=200, temperature=0.7):
        self.systems.append(system or "")
        return "noted"


def test_reply_prompt_explains_read_facts(tmp_path):
    from Memory_Drive.GraphMemory import GraphMemory
    from Executive_Drive.Workspace.workspace import GlobalWorkspace
    llm = CaptureLLM()
    ws = GlobalWorkspace(llm=llm, memory=GraphMemory(str(tmp_path / "m.sqlite")))
    mem = ws.memory
    mem.remember("The capital of Veloria is Marnhollow.", source="read", origin="atlas")
    ws._respond("capital of Veloria?", ["The capital of Veloria is Marnhollow."])
    assert '"(read in ...)"' in llm.systems[-1]
    assert "(read in atlas, just now) The capital of Veloria is Marnhollow." in llm.systems[-1]
