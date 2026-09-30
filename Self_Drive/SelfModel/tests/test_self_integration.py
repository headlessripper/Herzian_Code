"""Heavy, opt-in: real local-model self-unfolding and chapter writing.
Run with: .venv/Scripts/python.exe -m pytest -m integration Cognition/tests/test_self_integration.py -v
Deselected by default via pytest.ini's addopts."""

import pytest

pytestmark = pytest.mark.integration


def test_real_identity_birth_has_self(tmp_path):
    import llama_cpp  # noqa: F401  (native lib before torch-bearing imports)
    from Self_Drive.Identity.identity import Identity
    from Language_Drive.LLMRunner import LocalLLM

    ident = Identity.generate(seed=7, llm=LocalLLM())
    assert ident.persona.strip()
    assert ident.self_narrative.strip()
    assert "distinct individual" not in ident.system_prompt() or ident.persona in ident.system_prompt()


def test_real_chapter_writing(tmp_path):
    import llama_cpp  # noqa: F401
    from Self_Drive.SelfModel.autobiography import Autobiography
    from Language_Drive.LLMRunner import LocalLLM

    ab = Autobiography(path=str(tmp_path / "auto.json"))
    ch = ab.write_chapter(
        ["[user] my name is Nate and I love cognitive science | [alpha] wonderful"],
        "curious", LocalLLM())
    assert ch is not None and ch.text.strip()
