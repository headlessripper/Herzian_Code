"""Phase 8c end to end: a real sandboxed Brain on a fork plans a stage, looks it
up (offline fixture), quizzes itself after sleep + restart, and passes."""
import json
import os

import pytest

from Core import Alpha, telemetry
from Core.paths import STATE_DIR
from Executive_Drive.Curriculum import CurriculumRecord
from ProvingGround import forks
from ProvingGround.growth import grow
from ProvingGround.tests.test_phase8_end_to_end import ReadingLLM


class GrowLLM(ReadingLLM):
    def json(self, prompt, system=None, **kw):
        if system and "learn next" in system:
            return {"stage": "The Moon", "goal": "Know why the Moon looks the same.",
                    "topics": ["Tidal locking"]}
        if system and "quiz questions" in system:
            return {"items": [{"question": "Which body is tidally locked to Earth?",
                               "answer": "tidally locked"}]}
        return super().json(prompt, system, **kw)


@pytest.fixture
def fake_cortex(monkeypatch, tmp_path):
    monkeypatch.setattr(Alpha, "_LOCAL_LLM", GrowLLM())
    for key in ("ALPHA_STATE_DIR", "ALPHA_LIBRARY_DIR"):
        monkeypatch.delenv(key, raising=False)
    fx = tmp_path / "fx.json"
    fx.write_text(json.dumps({"pages": [{"title": "Tidal locking", "keywords": ["tidal"],
        "text": "The Moon is tidally locked to Earth. The same side of the Moon always faces Earth."}]}),
        encoding="utf-8")
    monkeypatch.setenv("ALPHA_LOOKUP_FIXTURE", str(fx))
    monkeypatch.setenv("ALPHA_LIBRARY_DIR", str(tmp_path / "lib"))
    yield
    telemetry.configure(None)


def test_a_fork_grows_one_stage(fake_cortex, tmp_path):
    live_before = sorted(os.listdir(STATE_DIR))
    (tmp_path / "live").mkdir()
    fdir = str(tmp_path / "forks")
    forks.fork("kid", source=str(tmp_path / "live"), forks_dir=fdir)
    r = grow("kid", 1, gate=False, forks_dir=fdir)
    (stage,) = r["stages"]
    assert stage["stage"] == "The Moon" and stage["facts"] >= 1
    assert stage["quiz"] == 1.0 and stage["status"] == "passed" and r["verdict"] == "ready"
    rec = CurriculumRecord(os.path.join(fdir, "kid", "curriculum.sqlite"))
    assert rec.covered_topics() == ["Tidal locking"]
    rec.close()
    assert sorted(os.listdir(STATE_DIR)) == live_before
    assert os.environ.get("ALPHA_STATE_DIR") is None
