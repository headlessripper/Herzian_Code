import numpy as np
import pytest

from Core import telemetry


@pytest.fixture(autouse=True)
def _off():
    telemetry.configure(None)
    yield
    telemetry.configure(None)


def test_unconfigured_record_is_a_silent_noop():
    telemetry.record("turn", surprise=0.5)
    assert telemetry.read("turn") == []


def test_round_trip_and_kind_filter(tmp_path):
    p = str(tmp_path / "t.sqlite")
    telemetry.configure(p)
    telemetry.record("turn", surprise=np.float32(0.25), acts=np.array([0.1, 0.2]))
    telemetry.record("consolidation", merged=2)
    turns = telemetry.read("turn")
    assert len(turns) == 1
    assert turns[0]["surprise"] == pytest.approx(0.25)
    assert turns[0]["acts"] == pytest.approx([0.1, 0.2])
    assert [e["kind"] for e in telemetry.read()] == ["turn", "consolidation"]
    # a fork's file can be read without reconfiguring
    telemetry.configure(None)
    assert len(telemetry.read(path=p)) == 2


def test_bad_path_never_raises(tmp_path):
    telemetry.configure(str(tmp_path / "missing_dir" / "t.sqlite"))
    telemetry.record("turn", x=1)          # no exception
    assert telemetry.configured_path() is None


def test_unserialisable_values_are_stringified(tmp_path):
    telemetry.configure(str(tmp_path / "t.sqlite"))
    telemetry.record("turn", obj=object())
    assert isinstance(telemetry.read("turn")[0]["obj"], str)
