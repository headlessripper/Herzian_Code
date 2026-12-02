"""Model orchestration: classify the request, rank the backends by what they have earned, judge the result,
and let the judgement change the next choice."""
import json

import pytest

from herzian.models import capabilities as C
from herzian.models import evaluate as E
from herzian.models import registry as R
from herzian.models import specialists as S
from herzian.models.backends import Backend, ExtractiveSummarizer

LOG = "\n".join([
    "Goal: make parse_config accept YAML files.",
    "Edited src/config.py to add a yaml branch in parse_config.",
    "Ran pytest tests/test_config.py: 2 failed because yaml was not installed.",
    "Decided to add pyyaml to requirements.txt because the loader needs it.",
    "Ran pytest tests/test_config.py again: all passed.",
    "Left: document the YAML option in README.md.",
] * 3)
DIFF = "diff --git a/src/config.py b/src/config.py\n--- a/src/config.py\n+++ b/src/config.py\n@@ -1 +1 @@\n-x = 1\n+x = 2\n"


class Fake(Backend):
    def __init__(self, name, reply, can=("complete",), where="gpu", up=True, fail=False):
        self.name, self.reply, self.can, self.where, self.up, self.fail = name, reply, can, where, up, fail
        self.model_id, self.calls = name, 0

    def available(self):
        return self.up

    def complete(self, messages, max_tokens):
        self.calls += 1
        if self.fail:
            raise RuntimeError("down")
        return self.reply(messages) if callable(self.reply) else self.reply

    def embed(self, texts):
        self.calls += 1
        return [[1.0, 0.5] for _ in texts]


@pytest.fixture
def order(monkeypatch):
    def set_order(role_setting, value):
        monkeypatch.setattr(R, role_setting, value)
    return set_order


# ---- classification -----------------------------------------------------------------------------------------------
@pytest.mark.parametrize("request_,role,modality", [
    ({"image": "abc", "question": "what is on screen?"}, "describe_image", "image"),
    ({"texts": ["a", "b"]}, "embed_code", "vectors"),
    ({"diff": DIFF}, "review", "code"),
    ({"text": DIFF}, "review", "code"),
    ({"text": "Name: Ann", "schema": {"name": "string"}}, "extract", "text"),
    ("Please summarize this thread for me", "summarize", "text"),
    ({"question": "Why does the cache miss after a restart?"}, "reason", "text"),
    ({"text": "just some notes"}, "summarize", "text"),
])
def test_requests_are_classified_by_shape_then_words(request_, role, modality):
    need = C.classify(request_)
    assert (need.role, need.modality) == (role, modality) and need.capability == C.ROLE_CAPABILITY[role]


def test_long_or_why_questions_are_hard():
    assert C.classify({"question": "Why is it slow?"}).difficulty == "hard"
    assert C.classify({"question": "Is it on?"}).difficulty == "easy"


# ---- judging ------------------------------------------------------------------------------------------------------
def test_a_grounded_summary_beats_an_empty_or_invented_one():
    good = E.judge("summarize", {"text": LOG}, "- Edited src/config.py parse_config yaml branch\n- pytest passed after pyyaml added to requirements.txt\n- Left: README.md")
    empty = E.judge("summarize", {"text": LOG}, "  ")
    invented = E.judge("summarize", {"text": LOG}, "- Rewrote app/server.go and lib/db.rs and web/index.tsx")
    assert good.quality > 0.6 > invented.quality and empty.quality == 0.0


def test_review_findings_must_point_into_the_diff():
    ok = E.judge("review", {"diff": DIFF}, json.dumps({"findings": [{"file": "src/config.py", "line": 1, "issue": "x"}]}))
    off = E.judge("review", {"diff": DIFF}, json.dumps({"findings": [{"file": "other.py", "line": 1, "issue": "x"}]}))
    junk = E.judge("review", {"diff": DIFF}, "looks fine to me")
    assert ok.quality > off.quality > junk.quality == 0.0


def test_extraction_and_vectors_are_checked_for_shape():
    schema = {"properties": {"name": {}, "age": {}}}
    assert E.judge("extract", {"schema": schema}, '{"name": "Ann", "age": 3}').quality == 1.0
    assert E.judge("extract", {"schema": schema}, "no json").quality == 0.0
    assert E.judge("embed_code", {"texts": ["a", "b"]}, ([[1.0, 0.0], [0.0, 1.0]], "m")).quality > 0.8
    assert E.judge("embed_code", {"texts": ["a", "b"]}, ([[1.0, 0.0], [0.0]], "m")).quality == 0.0


def test_cost_and_slowness_lower_suitability_not_quality():
    fast = E.judge("reason", {"question": "q"}, "an answer", "in-process", 10)
    slow = E.judge("reason", {"question": "q"}, "an answer", "remote", 60000)
    assert fast.quality == slow.quality and slow.suitability < fast.suitability and slow.cost > fast.cost == 0.0


# ---- routing ------------------------------------------------------------------------------------------------------
def test_a_poor_result_goes_to_the_next_backend_and_the_record_moves_the_choice(order):
    order("ROLE_SUMMARIZE", "a,b,none")
    a, b = Fake("a", "   "), Fake("b", "- Edited src/config.py parse_config yaml; pytest passed; README.md left")
    m = R.ModelRouter({"a": a, "b": b})
    assert m.pick("summarize") is a                       # the configured order is the prior
    assert S.summarize(m, LOG).startswith("- Edited")      # a's empty reply was judged and passed on
    assert m.last["summarize"]["backend"] == "b"
    for _ in range(int(R.EXPLORE_CALLS)):
        S.summarize(m, LOG)
    assert m.pick("summarize") is b and m.stats["summarize|a"]["quality"] == 0.0
    calls = a.calls
    S.summarize(m, LOG)
    assert a.calls == calls                                # a has lost its place: b answers first


def test_failures_fall_through_and_nothing_up_raises(order):
    order("ROLE_EXTRACT", "a,b,none")
    a, b = Fake("a", "", fail=True), Fake("b", '{"name": "Ann"}')
    m = R.ModelRouter({"a": a, "b": b})
    assert S.extract(m, "Ann", {"properties": {"name": {}}}) == {"name": "Ann"}
    assert m.stats["extract|a"]["fails"] == 1
    b.up = False
    a.fail = True
    with pytest.raises(R.NoBackend):
        m.run("extract", lambda x: x.complete([], 1))


def test_the_best_poor_result_is_used_when_no_backend_does_well(order):
    order("ROLE_REASON", "a,b,none")
    m = R.ModelRouter({"a": Fake("a", "q?", can=("reason",)), "b": Fake("b", "q?", can=("reason",))})
    out, verdict, name = m.run_judged("reason", lambda x: x.complete([], 1), {"question": "q?"})
    assert out == "q?" and verdict.quality < R.ACCEPT_QUALITY and name in ("a", "b")


def test_internal_mechanisms_serve_when_no_model_is_up(order):
    order("ROLE_SUMMARIZE", "specialist,extractive,none")
    m = R.ModelRouter({"specialist": Fake("specialist", "x", up=False), "extractive": ExtractiveSummarizer()})
    out = S.summarize(m, LOG)
    assert out and "src/config.py" in out and len(out) < len(LOG)
    assert m.last["summarize"]["backend"] == "extractive"


def test_a_backend_serves_only_roles_it_can(order):
    order("ROLE_REVIEW", "extractive,none")
    m = R.ModelRouter({"extractive": ExtractiveSummarizer()})
    assert m.pick("review") is None and S.review_diff(m, "task", DIFF) is None


def test_perception_and_reasoning_are_routed_to_their_own_models(order, tmp_path):
    order("ROLE_DESCRIBE_IMAGE", "vision,none")
    order("ROLE_REASON", "reasoner,none")
    seen = []
    vision = Fake("vision", lambda msgs: seen.append(msgs) or "A login form with an error banner.", can=("see",))
    reasoner = Fake("reasoner", "Because the cache key includes the PID.", can=("complete", "reason"), where="remote")
    m = R.ModelRouter({"vision": vision, "reasoner": reasoner})
    img = tmp_path / "s.png"
    img.write_bytes(b"\x89PNG fake")
    r = S.route(m, {"image": str(img), "question": "What is on screen?"})
    assert r["need"]["role"] == "describe_image" and r["backend"] == "vision" and "login form" in r["result"]
    part = seen[0][0]["content"][1]
    assert part["type"] == "image_url" and part["image_url"]["url"].startswith("data:image/png;base64,")
    r = S.route(m, {"question": "Why does the cache miss after a restart?"})
    assert r["need"]["role"] == "reason" and r["backend"] == "reasoner" and r["verdict"]["cost"] > 0


def test_route_with_nothing_to_serve_reports_the_need():
    r = S.route(None, "summarize this please")
    assert r["need"]["role"] == "summarize" and r["result"] is None


def test_status_shows_the_ranking_and_records_survive_a_restart(order, tmp_path):
    order("ROLE_SUMMARIZE", "a,extractive,none")
    path = str(tmp_path / "router.json")
    m = R.ModelRouter({"a": Fake("a", ""), "extractive": ExtractiveSummarizer()}, path)
    for _ in range(int(R.EXPLORE_CALLS) + 1):
        S.summarize(m, LOG)
    R.save_json(path, m.stats)
    again = R.ModelRouter({"a": Fake("a", ""), "extractive": ExtractiveSummarizer()}, path)
    st = again.status()["summarize"]
    assert st["ranked"][0] == "extractive" and st["stats"]["a"]["judged"] >= 1
