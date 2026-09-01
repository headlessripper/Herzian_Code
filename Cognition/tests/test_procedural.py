from GraphMemory import GraphMemory
from Cognition.procedural import ProceduralMemory


def test_repeated_success_raises_bias(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    pm = ProceduralMemory(mem)
    b0 = pm.bias("greeting", "respond")
    for _ in range(5):
        pm.record("greeting", "respond", success=True)
    b1 = pm.bias("greeting", "respond")
    assert b0 == 0.0 and 0.0 < b1 <= 1.0 and b1 > 0.3


def test_bias_saturates_in_unit_interval(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    pm = ProceduralMemory(mem)
    for _ in range(1000):
        pm.record("s", "a", success=True)
    assert 0.0 <= pm.bias("s", "a") <= 1.0


def test_strongest_returns_most_practiced(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    pm = ProceduralMemory(mem)
    pm.record("s", "a", success=True)
    for _ in range(3):
        pm.record("s", "b", success=True)
    top = pm.strongest("s", ["a", "b"])
    assert top is not None and top[0] == "b"


def test_failure_weakens_habit(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    pm = ProceduralMemory(mem)
    for _ in range(4):
        pm.record("s", "a", success=True)
    strong = pm.bias("s", "a")
    pm.record("s", "a", success=False)
    assert pm.bias("s", "a") <= strong
