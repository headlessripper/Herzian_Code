"""Loading a model is checked first: bundled specialists stay off the list and never become the cortex, a broken or
half-downloaded file or one too big for this PC is refused, and a refused load never stops the model already running."""
import os

import pytest

from herzian.server import runner as R
from herzian.tests.test_runner import run, write_gguf  # noqa: F401  (the fixture)


def test_bundled_specialists_are_hidden_from_the_model_list(run):   # noqa: F811
    write_gguf(os.path.join(run.models_dir, "LFM2.5-350M-Q8_0.gguf"), name="LFM2.5 350M")
    write_gguf(os.path.join(run.models_dir, "Qwen3-Embedding-0.6B-Q8_0.gguf"), name="Qwen3 Embedding")
    write_gguf(os.path.join(run.models_dir, "Mine-Q4_0.gguf"), name="Mine")
    assert [m["name"] for m in run.models()] == ["Mine"]


def test_unsafe_loads_are_refused_and_the_running_model_keeps_running(run, monkeypatch):   # noqa: F811
    good = os.path.join(run.models_dir, "Good-Q4_0.gguf")
    write_gguf(good, name="Good")
    from herzian.tests.test_runner import free_port
    run.start(good, {"port": free_port()})
    spec = os.path.join(run.models_dir, "LFM2.5-350M-Q8_0.gguf")
    write_gguf(spec)
    junk = os.path.join(run.models_dir, "Junk-Q4_0.gguf")
    with open(junk, "wb") as f:
        f.write(b"not a model")
    half = os.path.join(run.models_dir, "Half-Q4_0.gguf")
    write_gguf(half)
    open(half + ".part", "wb").close()
    for path, why in ((spec, "specialist"), (junk, "not a readable GGUF"), (half, "still downloading")):
        with pytest.raises(ValueError, match=why):
            run.start(path)
        assert run.status()["model"] == good and run.status()["state"] in ("loading", "running")


def test_a_model_too_big_for_this_pc_is_refused(run, monkeypatch):   # noqa: F811
    big = os.path.join(run.models_dir, "Big-Q4_0.gguf")
    write_gguf(big, name="Big")
    from herzian.server import sysinfo
    monkeypatch.setattr(sysinfo, "memory", lambda: {"totalMb": 4000, "usedMb": 3500})
    monkeypatch.setattr(sysinfo, "gpus", lambda: [])
    monkeypatch.setattr(run, "estimate", lambda p, s=None: {"totalMb": 9000})
    with pytest.raises(ValueError, match="needs about 9,000 MB"):
        run.start(big)
    monkeypatch.setattr(R, "LOAD_CHECK", False)
    assert run.preflight(big, run.settings(big)) == []
