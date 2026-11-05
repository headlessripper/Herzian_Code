"""The proof harness itself: stats, claims, a full run with fake contestants."""
from __future__ import annotations

import json

from Proof import run as R
from Proof.claims import CLAIMS
from Proof.stats import compare, mcnemar_exact, wilson


def test_wilson_and_mcnemar():
    lo, hi = wilson(10, 10)
    assert 0.69 < lo < 0.73 and hi == 1.0
    assert mcnemar_exact(0, 0) == 1.0
    assert round(mcnemar_exact(10, 0), 4) == 0.002
    assert compare({1: True, 2: True}, {1: False, 2: True}) == {"pairs": 2, "only_a": 1, "only_b": 0, "p": 1.0}


def test_claims_are_reproducible_and_their_answers_invented():
    for name, (gen, _) in CLAIMS.items():
        a, b = gen(7), gen(7)
        assert a.steps == b.steps and a.expect == b.expect
        assert gen(8).expect != a.expect
        assert a.steps[-1][0] == "probe"
        assert not any(a.expect.lower() in s[1].lower() for s in a.steps if s[0] == "probe")


class Remembers:
    """A fake mind that remembers everything it is told, across restarts."""
    told: list[str] = []

    def __init__(self, state_dir):
        self.state_dir = state_dir

    def turn(self, text):
        Remembers.told.append(text)
        return " ".join(Remembers.told[-8:]) if "?" in text else "ok", None

    def new_session(self): pass
    def sleep(self): pass
    def restart(self): pass
    def close(self): pass


class Forgets(Remembers):
    def turn(self, text):
        return "I don't know", None


def test_a_run_writes_evidence_and_a_verdict(tmp_path, monkeypatch):
    monkeypatch.setattr(R, "EVIDENCE_DIR", str(tmp_path))
    monkeypatch.setattr(R, "cortex_id", lambda: "fake")
    ev = R.run(["remembers"], ["alpha", "bare"], 10, progress=lambda *_: None, check_cortex=None,
               factories={"alpha": lambda d: (Remembers.told.clear(), Remembers(d))[1], "bare": Forgets})
    rows = [json.loads(line) for line in open(ev, encoding="utf-8")]
    assert len(rows) == 21                                     # meta + 10 trials x 2
    out = R.write_report(ev, str(tmp_path / "PROOF.md"))
    text = open(out, encoding="utf-8").read()
    assert "**PROVEN** (p=0.00195, 10:0)" in text
    # resuming plays nothing twice
    R.run(["remembers"], ["alpha", "bare"], 10, evidence=ev, progress=lambda *_: None, check_cortex=None,
          factories={"alpha": Remembers, "bare": Forgets})
    assert len(open(ev, encoding="utf-8").read().strip().split("\n")) == 21
