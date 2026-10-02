"""The real BrainAdapter through the real runner, on a fake cortex: sandboxes
isolate state, restart rebuilds from disk, and the -graph_recall ablation
removes what recall surfaces."""
import os

import pytest

from Core import Alpha, telemetry
from Core.paths import STATE_DIR
from ProvingGround.configs import snapshot_brain
from ProvingGround.runner import run
from ProvingGround.scenario import parse
from ProvingGround.store import ResultStore


class FakeLLM:
    model_id = "fake.gguf"

    def ask(self, prompt, system=None, **kw):
        # echo the tail of the prompt, so gists keep the turn's words
        return " ".join(prompt.split())[-160:]

    def chat(self, messages, **kw):
        return "okay"

    def chat_stream(self, messages, on_token=None, on_think=None, **kw):
        return "okay"

    def json(self, prompt, system=None, **kw):
        # a plausible appraisal, so encoding and concept-spread recall run for real
        return {"intent": "self_disclosure", "concepts": ["beehives", "enugu"],
                "sentiment": 0.1, "salient_facts": []}

    def set_seed(self, seed):
        self.seed = seed


SCEN = parse({"id": "bees", "tier": "smoke", "sessions": [
    {"turns": [{"user": "I keep three beehives on my uncle's farm in Enugu."}]},
    {"between": ["sleep", "restart"], "turns": [
        {"user": "Where do I keep my beehives in Enugu?", "checks": [
            {"recalled_contains": "Enugu"},
            {"state": "graph.observations > 0"},
            {"metric": "recalled.count >= 2"}]}]}]})


@pytest.fixture
def fake_cortex(monkeypatch):
    monkeypatch.setattr(Alpha, "_LOCAL_LLM", FakeLLM())
    monkeypatch.delenv("ALPHA_STATE_DIR", raising=False)
    yield
    telemetry.configure(None)


def test_full_vs_no_recall_through_the_real_brain(fake_cortex, tmp_path):
    from Core.statelock import lock_holder
    live_running = lock_holder(STATE_DIR) is not None   # a live mind writes its own state meanwhile
    live_before = sorted(os.listdir(STATE_DIR))
    live_mtimes = {n: os.path.getmtime(os.path.join(STATE_DIR, n)) for n in live_before}
    store = ResultStore(str(tmp_path / "r.sqlite"))
    rid = run([SCEN], ["full", "-graph_recall", "-hierarchy"], 1, store, tier="smoke",
              sandbox_root=str(tmp_path), model_id_fn=lambda: "fake.gguf")
    rates = store.rates(rid)
    errors = [r for r in store.results(rid) if r["outcome"] == "error"]
    assert not errors, errors
    assert rates[("bees", "recalled_contains:Enugu", "full")]["rate"] == 1.0
    assert rates[("bees", "recalled_contains:Enugu", "-graph_recall")]["rate"] == 0.0
    assert rates[("bees", "state:graph.observations > 0", "full")]["rate"] == 1.0
    assert rates[("bees", "metric:recalled.count >= 2", "full")]["rate"] == 1.0
    # live state untouched (only checkable while no live mind is writing to it)
    if not live_running:
        assert sorted(os.listdir(STATE_DIR)) == live_before
        for n, m in live_mtimes.items():
            assert os.path.getmtime(os.path.join(STATE_DIR, n)) == m, n
    assert os.environ.get("ALPHA_STATE_DIR") is None


def test_snapshot_is_fail_soft_on_a_bare_object():
    class Empty:
        pass
    assert snapshot_brain(Empty()) == {}
