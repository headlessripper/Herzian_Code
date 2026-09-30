from Self_Drive.Identity.identity import Identity


class FakeJSONLLM:
    def json(self, prompt, system=None, **kw):
        return {"persona": "I am me, warm and curious.",
                "manner": "gentle", "self_narrative": "I value learning."}


def test_generate_without_llm_leaves_self_fields_empty():
    ident = Identity.generate(seed=42)
    assert ident.persona == "" and ident.manner == "" and ident.self_narrative == ""
    # falls back to the mechanical persona template
    assert "distinct individual" in ident.system_prompt()


def test_generate_with_llm_populates_and_uses_self():
    ident = Identity.generate(seed=42, llm=FakeJSONLLM())
    assert ident.persona.startswith("I am me")
    assert ident.self_narrative == "I value learning."
    sp = ident.system_prompt()
    assert "I am me, warm and curious." in sp  # richer persona is used


def test_round_trip_preserves_self_fields():
    ident = Identity.generate(seed=42, llm=FakeJSONLLM())
    restored = Identity.from_dict(ident.to_dict())
    assert restored.persona == ident.persona
    assert restored.self_narrative == ident.self_narrative


def test_old_format_dict_loads():
    ident = Identity.generate(seed=42)
    d = ident.to_dict()
    d.pop("persona"); d.pop("manner"); d.pop("self_narrative")
    restored = Identity.from_dict(d)  # must not raise
    assert restored.persona == ""


def test_update_self_narrative(tmp_path):
    path = str(tmp_path / "id.json")
    ident = Identity.generate(seed=42)
    ident.save(path)
    ident.update_self_narrative("I have grown more patient.")
    assert ident.self_narrative == "I have grown more patient."
    reloaded = Identity.load(path)  # update_self_narrative did NOT save on its own
    assert reloaded.self_narrative == ""
