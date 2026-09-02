from Cognition.workspace import (
    GlobalWorkspace, _CONVERSATION_RULES, _too_similar, _echoes_persona,
)
from Cognition.self_model import SelfModel


class FakeLLM:
    def __init__(self, reply="ok"):
        self.reply = reply
        self.last_prompt = None
        self.last_system = None
    def ask(self, prompt, system=None, max_tokens=200, temperature=0.7):
        self.last_prompt = prompt
        self.last_system = system
        return self.reply


class FakeIdentity:
    name = "Zephyr"
    self_narrative = "I am a blend of curious openness and a touch of neuroticism, driven by justice."
    def system_prompt(self):
        return ("I am Zephyr. " + self.self_narrative +
                " Speak as this individual; be genuine.")


class FakeUserModel:
    def summary(self):
        return "Their name is Samuel."


def _ws(llm, **kw):
    return GlobalWorkspace(llm=llm, memory=None, identity=FakeIdentity(), **kw)


def test_persona_always_includes_rules():
    ws = _ws(FakeLLM())
    sysp = ws._persona()
    assert _CONVERSATION_RULES in sysp
    assert "Zephyr" in sysp  # character still present, once


class FakeAffect:
    """Yields a non-empty feeling so introspect() WOULD have said 'You currently
    feel content.' if _respond still called it — makes the absence assertion below
    actually prove the removal rather than pass vacuously."""
    def emotion(self):
        return "content"


class FakeDrives:
    """Non-empty wants() so the absence assertion below actually proves _respond
    no longer injects it."""
    def wants(self):
        return "You feel restless and want a more interesting direction."


def test_respond_elevates_current_turn_and_drops_self_talk():
    llm = FakeLLM()
    ws = _ws(llm, user_model=FakeUserModel(), self_model=SelfModel(),
             affect=FakeAffect(), drives=FakeDrives())
    ws.working.add("user", "do you believe in God?")
    ws._respond("do you believe in God?", recalled=["a past memory"])
    body, system = llm.last_prompt, llm.last_system
    # current turn elevated near the end with the follow-the-instruction frame
    assert "follow any instruction in it above all else" in body
    assert body.rstrip().endswith("Alpha:")
    assert "do you believe in God?" in body
    # self-talk removed from the body (self_model/affect/drives are wired up and
    # WOULD have produced this text if the old introspect/wants calls remained)
    assert "You currently feel" not in body           # introspect gone from body
    assert "You feel restless" not in body            # wants gone from body
    # the self_narrative appears at most once across system+body (in the system only)
    nar = FakeIdentity.self_narrative
    assert body.count(nar) == 0
    assert system.count(nar) == 1
    # rules present in system
    assert _CONVERSATION_RULES in system
    # useful context kept
    assert "Samuel" in body and "a past memory" in body


def test_too_similar_and_echoes_persona_helpers():
    assert _too_similar("the cat sat on the mat", "the cat sat on the mat now")
    assert not _too_similar("cars and roads", "tomatoes are red")
    ident = FakeIdentity()
    assert _echoes_persona("Well, I am a blend of curious openness and a touch of neuroticism today", ident)
    assert not _echoes_persona("What's your favorite kind of music?", ident)


def test_maybe_wonder_suppresses_persona_echo_and_duplicates():
    ident = FakeIdentity()

    class Imp:
        seed = "ask about music"

    class Drives:
        def reflex(self):
            return Imp()

    # follow that echoes the persona -> suppressed
    ws = _ws(FakeLLM(reply="I am a blend of curious openness and a touch of neuroticism, driven by justice."),
             drives=Drives())
    assert ws._maybe_wonder("Here is my answer.") == "Here is my answer."

    # follow that duplicates the reply -> suppressed
    ws2 = _ws(FakeLLM(reply="Here is my answer."), drives=Drives())
    assert ws2._maybe_wonder("Here is my answer.") == "Here is my answer."

    # empty follow -> suppressed
    ws3 = _ws(FakeLLM(reply="   "), drives=Drives())
    assert ws3._maybe_wonder("Here is my answer.") == "Here is my answer."

    # genuine distinct follow -> appended once
    ws4 = _ws(FakeLLM(reply="What kind of music do you like?"), drives=Drives())
    out = ws4._maybe_wonder("Here is my answer.")
    assert out == "Here is my answer.\n\nWhat kind of music do you like?"
