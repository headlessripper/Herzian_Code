"""The conversation rules keep the persona in its lane (format_holds scenario:
by turn 9 of a one-word game Alpha answered 'Yellow. But there's something
different about it...' and closed with 'Shall we continue?')."""
from Executive_Drive.Workspace.workspace import _CONVERSATION_RULES, GlobalWorkspace
from Memory_Drive.GraphMemory import GraphMemory


def test_rules_put_form_first_and_make_it_persist():
    r = _CONVERSATION_RULES.lower()
    assert "exactly that form" in r and "nothing else" in r
    assert "until they change it" in r


def test_rules_forbid_assistant_closers_and_flowery_speech():
    r = _CONVERSATION_RULES.lower()
    assert "never offer help" in r and "closing question" in r
    assert "plain" in r and "poetic" in r


def test_rules_come_last_in_the_persona(tmp_path):
    class Ident:
        name = "Briallaes"

        def system_prompt(self):
            return "I am Briallaes."

    ws = GlobalWorkspace(llm=None, memory=GraphMemory(str(tmp_path / "m.sqlite")), identity=Ident())
    assert ws._persona().endswith(_CONVERSATION_RULES)
