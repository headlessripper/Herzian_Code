import os

import pytest

pytest.importorskip("minigrid")

from Core.system_msg import msg
from ProvingGround.embodied.contestants import GridChatContestant, GridMindContestant, play_episode
from ProvingGround.embodied.grid import ENVS, GridEnv
from Self_Drive.Identity import Identity

TEMP = Identity.generate(seed=11).temperament


class FakeLLM:
    def __init__(self, reply):
        self.reply, self.calls = reply, []

    def chat(self, messages, **kw):
        self.calls.append(messages)
        return self.reply


class FakeAdapter:
    def __init__(self, reply):
        self.reply, self.turns, self.closed = reply, [], False

    def turn(self, text):
        self.turns.append(text)
        return type("R", (), {"reply": self.reply})()

    def close(self):
        self.closed = True


def test_bare_model_gets_the_rules_and_its_view_and_its_answer_is_used():
    llm = FakeLLM("forward")
    c = GridChatContestant(llm, seed=0)
    env = GridEnv(ENVS["empty"], seed=0)
    play_episode(env, c, 0)
    system = llm.calls[0][0]
    assert system["role"] == "system" and "get to the green goal square" in system["content"]
    assert msg("grid/instructions").split("$")[0] in system["content"]
    assert "Your view" in llm.calls[0][-1]["content"]
    assert c.invalid == 0
    assert max(len(m) for m in llm.calls) <= 2 + 40
    env.close()


def test_an_unparseable_answer_is_counted_and_replaced():
    c = GridChatContestant(FakeLLM("I am not sure what to do here at all, honestly, it is hard"), seed=0)
    env = GridEnv(ENVS["empty"], seed=0)
    eps = play_episode(env, c, 0)
    assert c.invalid == eps["steps"]
    env.close()


def test_full_mind_sees_its_map_and_gut_and_falls_back_on_the_organs():
    adapters = []

    def factory(name, state_dir):
        adapters.append(FakeAdapter("hmm, let me think about the whole situation for a while first"))
        return adapters[-1]

    before = os.environ.get("ALPHA_STATE_DIR")
    c = GridMindContestant(TEMP, seed=0, adapter_factory=factory)
    env = GridEnv(ENVS["empty"], seed=0)
    eps = play_episode(env, c, 0)
    text = adapters[0].turns[0]
    assert "get to the green goal square" in text
    assert "Your map of this place" in text and "Your sense of place" in text
    assert c.invalid == eps["steps"]
    assert eps["solved"]                       # the organs' suggestion carried it
    c.close()
    env.close()
    assert adapters[0].closed and os.environ.get("ALPHA_STATE_DIR") == before
