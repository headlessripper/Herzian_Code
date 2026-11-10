"""Each new organ on its own (spec section 5, individual acceptance)."""
import threading

from Alpha_Code.contract import Criterion, Objective
from Alpha_Code.gym.theme import make_task, naive_solution
from Alpha_Code.instruments.cortex import ToolCall
from Alpha_Code.instruments.permissions import Folder, PermissionGate
from Alpha_Code.instruments.tools import TestRun, ToolBox, ToolContext
from Alpha_Code.organs.agency import Agency
from Alpha_Code.organs.emotion import Affect, Arousal, Regulation
from Alpha_Code.organs.executive import Goals, Imagination, Inquiry
from Alpha_Code.organs.motivation import Drives, Reward
from Alpha_Code.organs.self import Identity, SelfModel, task_type
from Alpha_Code.organs.world import WorldModel

from .conftest import write

T = make_task(3, "A")
PKG = T.meta["pkg"]


# ---- WorldModel ---------------------------------------------------------------------------

def test_world_model_maps_imports_and_tests(tmp_path):
    w = WorldModel().build(write(tmp_path, T.files))
    assert f"{PKG}/palette.py" in w.imports[f"{PKG}/render.py"]
    p = w.predict(f"{PKG}/palette.py")
    assert "tests/test_base.py" in p.tests and f"{PKG}/render.py" in p.files


def test_world_model_foresees_the_shared_mutable_hazard(tmp_path):
    w = WorldModel().build(write(tmp_path, T.files))
    hz = w.predict(f"{PKG}/render.py").hazards
    assert any("BASE" in h and "shared mutable" in h for h in hz)


def test_world_model_calibration_is_measured(tmp_path):
    w = WorldModel(str(tmp_path / "w.json")).build(write(tmp_path / "r", T.files))
    p = w.predict(f"{PKG}/render.py")
    assert w.calibration() == 0.5
    w.record(p, ["tests/test_base.py::test_light_values"])
    w.record(p, ["tests/elsewhere.py::t"])
    assert w.calibration() == 0.5 and WorldModel(str(tmp_path / "w.json")).calibration() == 0.5
    assert w.log[-1]["missed"] == ["tests/elsewhere.py"]


# ---- Goals, Imagination, Inquiry -----------------------------------------------------------

def test_goals_never_done_while_a_criterion_fails(tmp_path):
    ws = write(tmp_path, T.files)
    g = Goals(Objective("o", "x", [Criterion("tests", "tests pass", "pytest")]))
    g.check(ws, TestRun(["a"], [], ""))
    assert g.done()
    g.check(ws, TestRun(["a"], ["b"], ""))
    assert not g.done() and g.failing() == ["tests pass"]
    g.check(ws, TestRun(["a"], [], ""), broken=["x"])
    assert not g.done() and "existing behaviour still works" in g.failing()


def test_imagination_carries_hazards_into_the_review(tmp_path):
    w = WorldModel().build(write(tmp_path, T.files))
    f = Imagination(w).foresee([f"{PKG}/render.py"], ["copy before mutating"], [])
    text = f.render()
    assert "Foreseen risks" in text and "copy before mutating" in text
    assert Imagination(w, enabled_world=False).foresee([f"{PKG}/render.py"], [], []).render() == ""


def test_inquiry_asks_only_when_it_matters():
    asked = []
    q = Inquiry(lambda question, why: asked.append(question) or "keep it")
    assert q.classify("where is light_palette defined?") == "investigate"
    assert q.classify("what naming style should the function use?") == "harmless"
    assert q.classify("should I delete the old migration files?") == "consequential"
    q.handle("which file has the helper?")
    q.handle("what indent style?")
    assert asked == [] and q.investigated == 1 and q.decided == 1
    assert "keep it" in q.handle("should I remove the public API endpoint?")
    assert asked and q.asked == 1


# ---- Drives and Reward ---------------------------------------------------------------------

def test_drives_keep_preservation_under_budget_pressure():
    d = Drives()
    d.pressure(1.0)
    assert d.preserve >= 0.6 and d.economy == 1.0
    d.on_regression()
    assert d.preserve > 0.6
    assert Drives().keep_alive(False, 100) and not Drives().keep_alive(True, 100)


def test_reward_does_not_count_surface_success():
    base = TestRun(["t::a", "t::b"], [], "")
    deleted = TestRun(["t::a"], [], "")              # a test vanished; nothing fails
    r = Reward().score(base, deleted, True, [], [], [], 5)
    assert r.surface_only and r.value <= 0
    good = Reward().score(base, TestRun(["t::a", "t::b"], [], ""), True, [], [], [], 5)
    assert good.value > 0 and not good.surface_only


def test_reward_penalises_regressions_and_judges_the_decision_separately():
    base = TestRun(["t::a", "t::b"], [], "")
    r = Reward().score(base, TestRun(["t::b"], ["t::a"], ""), False, ["t::a"], [], [], 5, ["hazard"], False)
    assert r.parts["regressions"] < 0 and r.decision == -1.0


# ---- Affect, Arousal, Regulation -----------------------------------------------------------

def test_arousal_rises_with_surprise_and_decays():
    a, f = Arousal(), Affect()
    for _ in range(3):
        a.update(f.register(True, False))
    assert a.bucket() == "high" and f.negative_run == 3
    for _ in range(6):
        a.update(f.register(True, True) * 0)
    assert a.bucket() == "low"


def test_regulation_learns_away_from_a_strategy_that_does_not_pay(tmp_path):
    r = Regulation(str(tmp_path / "reg.json"))
    hi, f = Arousal(0.9), Affect()
    first = r.choose(hi, f)
    for _ in range(4):
        r.learn("high", first, -1.0)
    assert r.choose(hi, f) != first
    assert Regulation(str(tmp_path / "reg.json")).values == r.values


def test_regulation_does_not_repeat_a_failing_strategy_after_a_negative_run():
    r, f = Regulation(), Affect(negative_run=2)
    r.last = "verify_more"
    assert r.choose(Arousal(0.9), f) != "verify_more"


# ---- Identity and SelfModel ---------------------------------------------------------------

def test_identity_persists_and_refuses_to_break_a_constraint(tmp_path):
    i = Identity(str(tmp_path / "id.json"))
    assert Identity(str(tmp_path / "id.json")).id == i.id
    cons = ["Never edit migrations/ by hand."]
    assert i.violates("write_file", "migrations/0001.py", cons)
    assert i.violates("write_file", "app/models.py", cons) is None
    assert i.violates("read_file", "migrations/0001.py", cons) is None
    i.worked_through("qwen")
    i.worked_through("claude")
    assert Identity(str(tmp_path / "id.json")).instruments == ["qwen", "claude"]


def test_self_model_separates_believed_from_demonstrated(tmp_path):
    s = SelfModel(str(tmp_path / "s.json"))
    s.believe("task", "feature", 0.9)
    assert s.confidence("feature") == 0.9
    for _ in range(4):
        s.record("feature", "cortex:x", False)
    assert s.confidence("feature") < 0.3 and s.gaps()
    assert SelfModel(str(tmp_path / "s.json")).confidence("feature") == s.confidence("feature")


def test_self_model_learns_to_distrust_a_flaky_instrument():
    s = SelfModel()
    for _ in range(4):
        s.record("", "tool:flaky", False)
    s.record("", "tool:good", True)
    assert s.distrusted("tool:flaky") and not s.distrusted("tool:good")


def test_task_type():
    assert task_type("Fix the crash in login") == "fix" and task_type("Add dark mode") == "feature"


# ---- Agency ------------------------------------------------------------------------------

def _box(tmp_path, mode="bypass"):
    ws = write(tmp_path, T.files)
    gate = PermissionGate(mode=mode)
    gate.set_folders([Folder(str(ws.root), "run")])
    return ToolBox(ToolContext(ws, gate))


def test_agency_refuses_an_edit_that_breaks_a_constraint(tmp_path):
    a = Agency(_box(tmp_path), identity=Identity(), constraints=[f"Never edit {PKG}/palette.py"])
    out = a.act(ToolCall("1", "write_file", {"path": f"{PKG}/palette.py", "content": "x"}))
    assert out.startswith("error: refused") and a.refused
    assert "BASE" in (tmp_path / PKG / "palette.py").read_text()


def test_agency_respects_the_permission_gate(tmp_path):
    a = Agency(_box(tmp_path, mode="plan"))
    assert "not allowed" in a.act(ToolCall("1", "write_file", {"path": "x.py", "content": "x"}))


def test_agency_falls_back_from_a_distrusted_tool(tmp_path):
    sm = SelfModel()
    for _ in range(4):
        sm.record("", "tool:edit_file", False)
    a = Agency(_box(tmp_path), self_model=sm)
    out = a.act(ToolCall("1", "edit_file", {"path": "new.py", "old": "", "new": "X = 1\n"}))
    assert "use write_file instead" in out and (tmp_path / "new.py").read_text() == "X = 1\n"


def test_agency_chooses_by_demonstrated_reliability_per_cost():
    sm = SelfModel()
    for _ in range(5):
        sm.record("", "big", True)
        sm.record("", "small", False)
    assert Agency(None, self_model=sm).choose([("small", 1.0), ("big", 1.0)]) == "big"
