from ProvingGround.cognition.contestants import OrganContestant
from ProvingGround.cognition.tier import COG_CONFIGS, run_cog_tier
from ProvingGround.store import ResultStore
from Self_Drive.Identity import Identity

TEMP = Identity.generate(seed=11).temperament


class AlwaysFirst:
    invalid = 0

    def begin(self, task):
        pass

    def choose(self, task):
        return task.options(organs=False)[0]

    def feedback(self, task, choice, outcome):
        pass

    def close(self):
        pass


def factory(config, seed):
    if config == "organs":
        return OrganContestant(TEMP, seed)
    if config == "boom":
        raise RuntimeError("no cortex")
    return AlwaysFirst()


def test_every_task_and_contestant_is_scored_into_the_store(tmp_path):
    store = ResultStore(str(tmp_path / "r.sqlite"))
    events = []
    rid = run_cog_tier(store, configs=["organs", "bare_llm", "boom"], contestant_factory=factory,
                       progress=events.append, model_id_fn=lambda: "fake")
    rows = store.results(rid)
    keys = {(r["scenario"], r["check_name"], r["config"]) for r in rows}
    assert ("igt", "net_last40 > 0", "organs") in keys
    assert ("reversal", "trials_to_criterion <= 15", "bare_llm") in keys
    assert ("wcst", "categories >= 3", "organs") in keys
    first = next(r for r in rows if r["scenario"] == "igt" and r["config"] == "bare_llm")
    assert first["outcome"] == "fail" and first["value"] == -40          # always deck A
    assert {r["outcome"] for r in rows if r["config"] == "boom"} == {"error"}
    assert store.run(rid)["tier"] == "cog" and store.run(rid)["finished"]
    assert len([e for e in events if e["event"] == "done"]) == 9
    assert COG_CONFIGS == ["organs", "bare_llm", "full"]
