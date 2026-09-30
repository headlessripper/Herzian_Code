"""Verifies the Phase 2 faculties compose the way Brain wires them, without booting
the GUI/audio: build a workspace with a self_model + user_model + real temp memory
and confirm one turn learns a user fact and produces a reply."""

from Memory_Drive.GraphMemory import GraphMemory
from Executive_Drive.Workspace.workspace import GlobalWorkspace
from Self_Drive.SelfModel.self_model import SelfModel
from Self_Drive.SelfModel.user_model import UserModel
from Self_Drive.SelfModel.autobiography import Autobiography


class FakeLLM:
    def ask(self, prompt, system=None, **kw):
        return "nice to meet you, Nate"


def test_phase2_faculties_compose(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    um = UserModel(path=str(tmp_path / "user.json"))
    ws = GlobalWorkspace(llm=FakeLLM(), memory=mem,
                         self_model=SelfModel(), user_model=um)
    reply = ws.process("my name is Nate")
    assert reply == "nice to meet you, Nate"
    # the disclosure is learned (held internally); a name needs confirming before it's surfaced
    assert any(r["kind"] == "name" and r["text"] == "Nate" for r in um._facts)

    # autobiography composes with real episodes + a fake llm
    ab = Autobiography(path=str(tmp_path / "auto.json"))
    ch = ab.write_chapter(["[user] my name is Nate | [alpha] hi"], "curious", FakeLLM())
    assert ch is not None and ch.text
