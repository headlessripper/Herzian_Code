"""P3: verification calibrated from outcomes. Audits catch failures targeted runs missed; the missed tests are
linked to what changed, and a project whose targeted runs keep missing is verified in full."""
import herzian.core.verify as V

from .conftest import write

# calc.py is tested by tests/test_calc.py (same name) but ALSO by tests/test_report.py, which a name match misses.
REPO = {
    "calc.py": "def add(a, b):\n    return a + b\n",
    "report.py": "from calc import add\n\n\ndef total(xs):\n    out = 0\n    for x in xs:\n        out = add(out, x)\n    return out\n",
    "tests/test_calc.py": "from calc import add\n\n\ndef test_add():\n    assert add(2, 2) == 4\n",
    "tests/test_report.py": "from report import total\n\n\ndef test_total():\n    assert total([1, 2, 3]) == 6\n",
}
BROKEN = "def add(a, b):\n    return a + b if b != 3 else a\n"        # passes test_calc, breaks test_report


def test_an_audit_catches_a_missed_failure_and_the_link_is_learned(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "VERIFY_AUDIT_EVERY", 1)
    ws = write(tmp_path / "repo", REPO)
    cal = V.Calibration(str(tmp_path / "cal.json"))
    (ws.root / "calc.py").write_text(BROKEN, encoding="utf-8")
    plain = V.Verifier(ws, has_tests=True, project="p").verify(["calc.py"])
    assert plain.tier == "targeted" and plain.ok                                     # the targeted run misses it
    v = V.Verifier(ws, has_tests=True, project="p", calibration=cal).verify(["calc.py"])
    assert v.tier == "full" and not v.ok and any("test_total" in f for f in v.failing())   # the audit catches it
    again = V.Calibration(str(tmp_path / "cal.json"))                               # learned, and kept
    assert again.links("p", ["calc.py"]) == ["tests/test_report.py"]
    monkeypatch.setattr(V, "VERIFY_AUDIT_EVERY", 0)
    nxt = V.Verifier(ws, has_tests=True, project="p", calibration=again)
    assert nxt.plan(["calc.py"]) == ("targeted", ["tests/test_calc.py", "tests/test_report.py"])


def test_audits_run_only_every_nth_time(tmp_path, monkeypatch):
    monkeypatch.setattr(V, "VERIFY_AUDIT_EVERY", 3)
    cal = V.Calibration(None)
    assert [cal.audit_due("p") for _ in range(6)] == [False, False, True, False, False, True]


def test_a_project_that_keeps_escaping_is_verified_in_full(tmp_path, monkeypatch):
    ws = write(tmp_path / "repo", REPO)
    cal = V.Calibration(None)
    cal.record_audit("p", ["calc.py"], ["tests/test_x.py::t"])
    assert V.Verifier(ws, has_tests=True, project="p", calibration=cal).plan(["calc.py"])[0] == "targeted"  # one audit is not enough
    cal.record_audit("p", ["report.py"], [])
    cal.record_audit("p", ["report.py"], ["tests/test_y.py::t"])
    assert cal.escape_rate("p") > V.VERIFY_ESCAPE_MAX
    assert V.Verifier(ws, has_tests=True, project="p", calibration=cal).plan(["calc.py"]) == ("full", ["tests"])
    assert V.Verifier(ws, has_tests=True, project="other", calibration=cal).plan(["calc.py"])[0] == "targeted"
