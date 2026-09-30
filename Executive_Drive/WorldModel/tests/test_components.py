from Executive_Drive.WorldModel import GoalNode, GoalTree, ValueSystem, WorldModel


# ---- world model ----------------------------------------------------------
def test_world_model_predicts_learned_transition(seeded_memory):
    wm = WorldModel(seeded_memory)
    pred = wm.predict("start", "walk")
    assert pred.next_state == "p1"
    assert pred.confidence == 1.0


def test_world_model_unknown_transition(seeded_memory):
    wm = WorldModel(seeded_memory)
    pred = wm.predict("p1", "grab")  # never learned
    assert pred.next_state is None
    assert pred.confidence == 0.0


def test_world_model_simulates_a_path(seeded_memory):
    wm = WorldModel(seeded_memory)
    rollout = wm.simulate("start", ["walk", "walk", "walk"])
    assert [p.next_state for p in rollout] == ["p1", "p2", "goal"]


def test_world_model_learns_new_transition(memory):
    wm = WorldModel(memory)
    wm.learn("a", "go", "b")
    assert wm.predict("a", "go").next_state == "b"


# ---- goals ----------------------------------------------------------------
def test_goal_tree_active_goal_and_rewards(goal_tree):
    assert goal_tree.active_goal().target_state == "goal"
    assert goal_tree.reward_map() == {"goal": 10.0}
    assert goal_tree.all_achieved() is False


def test_goal_progress_marks_achieved(goal_tree):
    goal_tree.mark_progress("goal")
    assert goal_tree.all_achieved() is True
    assert goal_tree.active_goal() is None


def test_goal_hierarchy_prioritizes_leaves():
    root = GoalNode("big", priority=1.0)
    root.add(GoalNode("cheap", level="action", priority=2.0, target_state="s1"))
    root.add(GoalNode("valuable", level="action", priority=9.0, target_state="s2"))
    tree = GoalTree(root)
    assert tree.active_goal().target_state == "s2"  # highest priority first


# ---- value (dopamine RPE / TD) -------------------------------------------
def test_value_converges_to_reward():
    vs = ValueSystem(alpha=0.5, gamma=0.9)
    rpes = []
    for _ in range(10):
        rpe = vs.update("s", "a", reward=1.0, next_state="terminal")
        rpes.append(rpe)
    assert rpes[0] == 1.0                 # first time: fully unexpected
    assert rpes[-1] < rpes[0]             # error shrinks as value is learned
    assert 0.9 < vs.q("s", "a") <= 1.0    # Q approaches the reward


def test_positive_and_negative_rpe():
    vs = ValueSystem(alpha=0.5, gamma=0.9)
    assert vs.update("s", "good", reward=5.0, next_state="t") > 0   # better than expected
    assert vs.update("s", "bad", reward=-5.0, next_state="t") < 0   # worse than expected
