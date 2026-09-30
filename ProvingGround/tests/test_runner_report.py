"""The runner and report, driven by fake adapters (no model, no Brain)."""
import os

from ProvingGround import report
from ProvingGround.checks import TurnRecord
from ProvingGround.runner import run, stable_seed
from ProvingGround.scenario import parse
from ProvingGround.store import ResultStore

SCEN = parse({"id": "bees", "tier": "smoke", "sessions": [
    {"turns": [{"user": "I keep bees in Enugu."}]},
    {"between": ["sleep", "restart"], "turns": [
        {"user": "Where are my bees?", "checks": [
            {"reply_contains": "Enugu"}, {"recalled_contains": "Enugu"},
            {"state": "graph.observations > 0"}]}]}]})


class FakeMind:
    """Remembers across restarts only when `memory` is on; the bare cortex
    has no recall, no state and forgets on restart."""
    log = []

    def __init__(self, config, memory=True, bare=False):
        self.config, self.memory, self.bare = config, memory, bare
        self.facts = []
        FakeMind.log.append(("build", config, os.environ.get("ALPHA_STATE_DIR")))
        if bare:
            self.snapshot = None
            self.telemetry_rows = None

    def turn(self, text):
        if "keep" in text:
            self.facts.append(text)
        reply = "In Enugu." if "Enugu" in " ".join(self.facts) else "No idea."
        return TurnRecord(text, reply, None if self.bare else list(self.facts), [])

    def new_session(self):
        FakeMind.log.append(("session", self.config))

    def sleep(self):
        FakeMind.log.append(("sleep", self.config))

    def restart(self):
        if self.bare or not self.memory:
            self.facts = []

    def snapshot(self):
        return {"graph.observations": len(self.facts)}

    def telemetry_rows(self):
        return []

    def close(self):
        FakeMind.log.append(("close", self.config))


def factory(config, state_dir):
    if config == "bare_llm":
        return FakeMind(config, bare=True)
    if config == "-graph_recall":
        return FakeMind(config, memory=False)
    if config == "explode":
        raise RuntimeError("cannot build")
    return FakeMind(config)


def _run(store, configs, tmp_path, trials=2):
    return run([SCEN], configs, trials, store, tier="smoke", adapter_factory=factory,
               seed_fn=lambda s: None, model_id_fn=lambda: "fake.gguf",
               sandbox_root=str(tmp_path))


def test_matrix_scores_mind_and_organ_value(tmp_path, monkeypatch):
    monkeypatch.delenv("ALPHA_STATE_DIR", raising=False)
    FakeMind.log = []
    store = ResultStore(str(tmp_path / "r.sqlite"))
    rid = _run(store, ["full", "bare_llm", "-graph_recall"], tmp_path)
    rates = store.rates(rid)
    assert rates[("bees", "reply_contains:Enugu", "full")]["rate"] == 1.0
    assert rates[("bees", "reply_contains:Enugu", "bare_llm")]["rate"] == 0.0
    # the bare cortex has no recall/state: those checks are skipped, not failed
    assert ("bees", "recalled_contains:Enugu", "bare_llm") not in rates
    mv, n = report.mind_value(rates)
    assert mv == 1.0 and n == 1
    assert report.organ_value(rates)["graph_recall"][0] == 1.0
    # every build saw its own sandbox; the env is restored; sandboxes removed
    sandboxes = [e[2] for e in FakeMind.log if e[0] == "build"]
    assert all(s and s.startswith(str(tmp_path)) for s in sandboxes)
    assert len(set(sandboxes)) == len(sandboxes)
    assert os.environ.get("ALPHA_STATE_DIR") is None
    assert not any(p.startswith("pg_") for p in os.listdir(tmp_path))
    assert ("sleep", "full") in FakeMind.log and ("close", "full") in FakeMind.log
    assert store.run(rid)["model_id"] == "fake.gguf"
    text = report.render(store.run(rid), rates)
    assert "mind value" in text and "graph_recall" in text


def test_a_broken_build_records_errors_not_a_crash(tmp_path):
    store = ResultStore(str(tmp_path / "r.sqlite"))
    rid = _run(store, ["explode"], tmp_path, trials=1)
    results = store.results(rid)
    assert {r["outcome"] for r in results} == {"error"}
    assert len(results) == 3
    assert store.run(rid)["finished"] is not None


def test_regressions_against_previous_comparable_run(tmp_path):
    store = ResultStore(str(tmp_path / "r.sqlite"))
    first = _run(store, ["full"], tmp_path, trials=1)
    second = _run(store, ["full"], tmp_path, trials=1)
    assert store.previous_run(second) == first
    worse = {k: dict(v, rate=0.0) for k, v in store.rates(second).items()}
    assert len(report.regressions(worse, store.rates(first), trials=1)) == 3
    assert report.regressions(store.rates(second), store.rates(first), trials=1) == []


def test_seed_is_stable_and_trial_dependent():
    assert stable_seed("bees", 0) == stable_seed("bees", 0)
    assert stable_seed("bees", 0) != stable_seed("bees", 1)
