"""Every scenario of the harness benchmark (herzian/proof/harness_bench.py) must pass."""
import pytest

from herzian.proof import harness_bench as HB


@pytest.mark.parametrize("name,fn", HB.SCENARIOS, ids=[n for n, _ in HB.SCENARIOS])
def test_scenario(name, fn):
    (r,) = HB.run([fn.__name__])
    assert r.ok, f"{name}: {r.evidence}"
