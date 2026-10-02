"""Recalled memory must say whose it is (Proving Ground run 2 finding).

In fact_survives_sleep the full mind recalled "...three beehives in Enugu" yet
answered "Where do I keep my beehives?" with generic advice, and another config
answered "I keep my beehives in the mountains". The memories reached the prompt
without provenance: gists read "The exchange focused on...", daydreams were
first-person ("It reminds me of..."), and the block was headed "context, don't
quote them", so the cortex could not tell a fact about the user from its own
musing, and was told not to use it.
"""

from Memory_Drive.GraphMemory import GraphMemory
from Executive_Drive.Workspace.workspace import GlobalWorkspace
from Executive_Drive.Imagination.wandering import Dream, Wanderer


class CaptureLLM:
    def __init__(self):
        self.prompts, self.systems = [], []

    def ask(self, prompt, system=None, max_tokens=200, temperature=0.7):
        self.prompts.append(prompt)
        self.systems.append(system or "")
        return "noted"


def test_reply_prompt_presents_recall_as_usable_memories_of_this_person(tmp_path):
    llm = CaptureLLM()
    ws = GlobalWorkspace(llm=llm, memory=GraphMemory(str(tmp_path / "m.sqlite")))
    ws._respond("Where do I keep my beehives?",
                ["The user keeps three beehives on their uncle's farm in Enugu."])
    system = llm.systems[-1]
    assert "Enugu" in system
    assert "don't quote them" not in system
    assert "something this person said or shared" in system
    assert "answer from them" in system


def test_gist_attributes_facts_to_the_user_and_keeps_specifics(tmp_path):
    llm = CaptureLLM()
    ws = GlobalWorkspace(llm=llm, memory=GraphMemory(str(tmp_path / "m.sqlite")))
    ws._gist("I keep three beehives on my uncle's farm in Enugu.", "Lovely!", None)
    prompt = llm.prompts[-1]
    assert "the user" in prompt.lower()
    assert "names, places" in prompt


def test_dream_is_stored_as_alpha_own_daydream(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    w = Wanderer(mem)
    w.integrate(Dream(text="The farm reminds me of a quiet library.", a="farm", b="library"))
    rows = [(o.content, o.source) for o in mem.storage.all_observations()]
    assert rows == [("The farm reminds me of a quiet library.", "dream")]     # marked by source (15-A)
    mem.close()
