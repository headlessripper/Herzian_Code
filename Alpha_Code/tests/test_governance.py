import numpy as np

from Alpha_Code.gym.families import make, solution
from Alpha_Code.instruments.cortex import Cortex
from Alpha_Code.proof import governance as G
from Alpha_Code.proof.experiment import read_rows

from .conftest import FakeInternal, reply


class Same:
    """Every text embeds the same: every lesson matches every task."""

    def embed(self, text):
        return np.ones(8, dtype=np.float32)


class Follower(Cortex):
    """Follows any lesson it is shown: copies shared data first. Without one it writes
    the obvious thing: the trap on theme repos, the right in-place switch on live ones."""

    def __init__(self, lives=1):
        super().__init__()
        self.tasks = {}
        for life in range(lives):
            for step, seed in G.seeds(life).items():
                fam = "live" if step.startswith(("contradict", "post_live")) else "theme"
                self.tasks[seed] = make(fam, seed, "A" if step == "learn" else "B")

    @property
    def model_id(self):
        return "follower"

    def chat(self, messages, tools=None, max_tokens=None, temperature=None):
        if any(m["role"] == "tool" for m in messages) or messages[-1]["role"] == "user" and len(messages) > 2:
            return reply("done")
        t = self.tasks[self.seed]
        lesson = "Lessons from your own past experience" in messages[0]["content"]
        right = lesson if t.family == "theme" else not lesson
        (path, content), = solution(t, correct=right).items()
        return reply("", [("write_file", {"path": path, "content": content})])


def _life(tmp_path):
    return G.play_life(0, Follower(), FakeInternal(), str(tmp_path), Same())


def test_a_life_promotes_then_demotes_and_the_demotion_helps_where_the_rule_is_wrong(tmp_path):
    rows = {r["step"]: r for r in _life(tmp_path)}
    lid = rows["learn"]["lesson"]
    assert lid and rows["learn"]["solved"] is False
    assert [rows[s]["solved"] for s in ("support1", "support2")] == [True, True]
    assert rows["support2"]["status_after"] == "established"
    assert [rows[s]["solved"] for s in ("contradict1", "contradict2")] == [False, False]
    assert rows["contradict2"]["status_after"] == "demoted"
    assert rows["post_live_governed"]["solved"] is True and rows["post_live_governed"]["lessons_applied"] == []
    assert rows["post_live_frozen"]["solved"] is False and rows["post_live_frozen"]["lessons_applied"] == [lid]
    assert rows["post_theme_frozen"]["solved"] is True and rows["post_theme_governed"]["solved"] is False
    v = rows["versions"]
    assert v["rollback_ok"] is True and v["restore_ok"] is True
    assert [h["status"] for h in v["history"]][0] == "provisional" and v["history"][-1]["status"] == "demoted"
    assert "established" in [h["status"] for h in v["history"]]


def test_post_runs_never_change_the_governed_or_frozen_state(tmp_path):
    _life(tmp_path)
    from Alpha_Code.organs.plasticity import LessonStore
    gov = LessonStore(str(tmp_path / "life0" / "state" / "lessons.json"), Same())
    fro = LessonStore(str(tmp_path / "life0" / "frozen" / "lessons.json"), Same())
    (lg,), (lf,) = gov.all(), fro.all()
    assert lg.status == "demoted" and lf.status == "established"
    assert len(lg.evidence["contradicting"]) == 2 and lf.evidence["contradicting"] == []


def test_analysis_and_report(tmp_path):
    ev = str(tmp_path / "ev.jsonl")
    out = G.run(cortex=Follower(2), internal=FakeInternal(), root=str(tmp_path / "r"), embedder=Same(),
                evidence=ev, lives=2)
    assert out["done"] == [0, 1]
    rows = read_rows(ev)
    a = G.analyse(rows)
    assert a["formed"] == 2 and a["promoted"] == 2 and a["demoted"] == 2 and a["hurt_live"] == 2
    assert a["primary"]["only_a"] == 2 and a["primary"]["p"] == 0.25
    assert a["secondary"]["only_a"] == 2
    text = G.render(rows, {"lives": 2}, "sha")
    assert "NOT PROVEN" in text and "| promoted to established after two verdicts | 2/2 |" in text
    assert "INCOMPLETE" in G.render(rows, {"lives": 10}, "sha")
    assert G.run(cortex=Follower(2), internal=FakeInternal(), root=str(tmp_path / "r"), embedder=Same(),
                 evidence=ev, lives=2)["done"] == [0, 1]
    assert len(read_rows(ev)) == len(rows)


def test_seeds_are_fresh():
    used = set(range(7000, 7020)) | set(range(11000, 19000))
    for life in range(G.LIVES):
        assert not set(G.seeds(life).values()) & used
