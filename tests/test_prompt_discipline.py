from Memory_Drive.GraphMemory import GraphMemory

from Executive_Drive.Workspace.workspace import (
    GlobalWorkspace, _CONVERSATION_RULES, _too_similar, _echoes_persona,
)
from Self_Drive.SelfModel.self_model import SelfModel


class RoleCapturingLLM:
    """Captures the chat messages so we can assert role structure."""
    def __init__(self, reply="ok"):
        self.reply = reply; self.last_messages = None; self.last_stop = None
    def chat(self, messages, stop=None, **kw):
        self.last_messages = messages; self.last_stop = stop; return self.reply
    def chat_stream(self, messages, stop=None, on_token=None, **kw):
        self.last_messages = messages; self.last_stop = stop
        if on_token: on_token(self.reply)
        return self.reply


def test_respond_uses_chat_roles_not_alpha_suffix(tmp_path):
    llm = RoleCapturingLLM("A black hole is a region of spacetime.")
    ws = GlobalWorkspace(llm=llm, memory=GraphMemory(str(tmp_path / "m.sqlite")))
    ws._respond("what is a black hole", recalled=[], confidence=None)
    msgs = llm.last_messages
    assert msgs[0]["role"] == "system"                       # persona is system
    assert msgs[-1]["role"] == "user"                        # last turn is the user
    # No completion-style scaffolding anywhere in the content:
    blob = "\n".join(m["content"] for m in msgs)
    assert "Alpha:" not in blob and "\nUser:" not in blob
    # A stop guard is set so the model can't script extra turns:
    assert llm.last_stop and any("Alpha" in s or "User" in s for s in llm.last_stop)


def test_respond_does_not_duplicate_current_user_turn(tmp_path):
    """Finding 2 (task 2 review): process() adds the user turn to working memory
    BEFORE calling _respond, so working.as_messages() already ends with the
    current user turn. _respond must not append a second identical trailing
    user message that would send the same turn to the model twice, back to
    back, on every real production turn."""
    llm = RoleCapturingLLM("A black hole is a region of spacetime.")
    ws = GlobalWorkspace(llm=llm, memory=GraphMemory(str(tmp_path / "m.sqlite")))
    user_text = "what is a black hole"
    ws.working.add("user", user_text)             # mirrors process()'s ordering
    ws._respond(user_text, recalled=[], confidence=None)
    msgs = llm.last_messages
    user_turns = [m for m in msgs if m["role"] == "user" and m["content"] == user_text]
    assert len(user_turns) == 1                    # exactly one, not two back-to-back
    assert msgs[-1]["role"] == "user"
    assert msgs[-1]["content"] == user_text
    # the two trailing messages must not both be this identical user turn
    assert not (len(msgs) >= 2 and msgs[-2]["role"] == "user"
                and msgs[-2]["content"] == user_text)


def test_budget_trims_oldest_history_under_cap():
    from Language_Drive.LLMRunner.llm import budget_messages
    big = [{"role": "system", "content": "S"}]
    big += [{"role": "user", "content": "x" * 4000} for _ in range(20)]
    big += [{"role": "user", "content": "final question"}]
    out = budget_messages(big, max_tokens=1000)
    assert out[0]["role"] == "system"                        # system kept
    assert out[-1]["content"] == "final question"            # latest kept
    assert len(out) < len(big)                               # middle trimmed


def test_budget_clips_oversized_system_messages():
    """Finding 1 (task 2 review): system content must be hard-capped too two
    system messages whose combined length blows the budget must not sail through
    unclipped (that's the unguarded path D11 exists to prevent). The first
    (persona) system message should survive intact; the second (context/reasoning
    note) is the growable one that gets clipped."""
    from Language_Drive.LLMRunner.llm import budget_messages
    persona = {"role": "system", "content": "PERSONA " * 50}       # ~450 chars
    context = {"role": "system", "content": "y" * 20000}           # way oversized
    messages = [persona, context]
    out = budget_messages(messages, max_tokens=200)                # budget = 800 chars

    total_len = sum(len(m["content"]) for m in out)
    assert total_len <= 800                                        # never exceeds budget
    systems = [m for m in out if m["role"] == "system"]
    assert systems, "system messages must be kept"
    assert systems[0]["content"] == persona["content"]              # persona preserved whole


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
    feel content.' if _respond still called it makes the absence assertion below
    actually prove the removal rather than pass vacuously."""
    def emotion(self):
        return "content"


class FakeDrives:
    """Non-empty wants() so the absence assertion below actually proves _respond
    no longer injects it."""
    def wants(self):
        return "You feel restless and want a more interesting direction."


def test_respond_elevates_current_turn_and_drops_self_talk():
    # A1: with a chat-role rewrite, recalled/user-context lives in a system note and
    # the final user turn carries no completion-style framing or "Alpha:" cue this
    # test was written for the old single-user-blob prompt and is updated accordingly
    # (see task-2-brief.md Step 5: update assertions that looked for the old blob shape).
    llm = FakeLLM()
    ws = _ws(llm, user_model=FakeUserModel(), self_model=SelfModel(),
             affect=FakeAffect(), drives=FakeDrives())
    ws.working.add("user", "do you believe in God?")
    ws._respond("do you believe in God?", recalled=["a past memory"])
    body, system = llm.last_prompt, llm.last_system
    # no completion-style scaffolding anywhere
    assert "Alpha:" not in body and "\nUser:" not in body
    assert "do you believe in God?" in body
    # self-talk removed (self_model/affect/drives are wired up and WOULD have produced
    # this text if the old introspect/wants calls remained)
    assert "You currently feel" not in body           # introspect gone
    assert "You feel restless" not in body            # wants gone
    assert "You currently feel" not in system
    assert "You feel restless" not in system
    # the self_narrative appears exactly once, in the system persona (never in the body)
    nar = FakeIdentity.self_narrative
    assert body.count(nar) == 0
    assert system.count(nar) == 1
    # rules present in system
    assert _CONVERSATION_RULES in system
    # useful context kept now carried as system-side context, not stuffed into the body
    assert "Samuel" in system and "a past memory" in system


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
