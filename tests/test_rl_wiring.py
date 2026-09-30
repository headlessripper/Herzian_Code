import ast


def _src():
    return open("Core/Alpha.py", encoding="utf-8").read()


def test_action_path_reinforces_with_reward_not_success():
    src = _src()
    # the fake "success=True" record in the action path is gone
    assert "record(intent.action, intent.action, success=True)" not in src
    # and the action path now reinforces with a reward signal
    assert "reinforce(intent.action, intent.action" in src
    assert "RewardSignal" in src and "text_valence" in src


def test_workspace_gets_a_reasoning_policy():
    src = _src()
    assert 'ProceduralMemory(self.mind.memory, relation="reasoning")' in src
    assert "reasoning_policy=" in src


def test_reward_symbols_imported():
    src = _src()
    tree = ast.parse(src)
    imported = set()
    for n in ast.walk(tree):
        if isinstance(n, ast.ImportFrom) and n.module and "reward" in n.module:
            imported.update(a.name for a in n.names)
    assert {"RewardSignal", "text_valence"} <= imported
