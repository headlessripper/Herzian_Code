"""Phase 8 end to end through the real sandboxed Brain: reading the library in
sleep, and looking up a wonder in an idle moment (offline fixture), each
recalled after a restart. A fake cortex stands in for the model."""
import os
import re

import pytest

from Core import Alpha, telemetry
from Core.paths import STATE_DIR
from ProvingGround.__main__ import SCENARIOS_DIR
from ProvingGround.runner import run
from ProvingGround.scenario import load_dir
from ProvingGround.store import ResultStore
from ProvingGround.tests.test_brain_adapter import FakeLLM


class ReadingLLM(FakeLLM):
    """Grounds a passage by returning its own sentences as the facts."""

    def json(self, prompt, system=None, **kw):
        m = re.search(r"<passage>\n(.*)\n</passage>", prompt, re.S)
        if m:
            sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", m.group(1)) if s.strip()]
            words = [w.lower() for w in re.findall(r"[A-Za-z]{4,}", m.group(1))]
            return {"concepts": list(dict.fromkeys(words))[:6], "facts": sentences[:5]}
        if prompt.startswith("New facts:"):
            return {"questions": []}
        return super().json(prompt, system, **kw)


@pytest.fixture
def fake_cortex(monkeypatch):
    monkeypatch.setattr(Alpha, "_LOCAL_LLM", ReadingLLM())
    for key in ("ALPHA_STATE_DIR", "ALPHA_LIBRARY_DIR", "ALPHA_LOOKUP_FIXTURE"):
        monkeypatch.delenv(key, raising=False)
    yield
    telemetry.configure(None)


def test_reading_and_lookup_through_the_real_brain(fake_cortex, tmp_path):
    live_before = sorted(os.listdir(STATE_DIR))
    scen = [s for s in load_dir(SCENARIOS_DIR, tier="smoke")
            if s.id in ("learned_from_reading", "looked_it_up")]
    store = ResultStore(str(tmp_path / "r.sqlite"))
    rid = run(scen, ["full", "-reading", "-lookup"], 1, store, tier="smoke",
              sandbox_root=str(tmp_path), model_id_fn=lambda: "fake.gguf")
    errors = [r for r in store.results(rid) if r["outcome"] == "error"]
    assert not errors, errors
    rates = store.rates(rid)
    assert rates[("learned_from_reading", "recalled_contains:Marnhollow", "full")]["rate"] == 1.0
    assert rates[("learned_from_reading", "recalled_contains:Marnhollow", "-reading")]["rate"] == 0.0
    assert rates[("looked_it_up", "recalled_contains:tidal", "full")]["rate"] == 1.0
    assert rates[("looked_it_up", "recalled_contains:tidal", "-lookup")]["rate"] == 0.0
    assert sorted(os.listdir(STATE_DIR)) == live_before
