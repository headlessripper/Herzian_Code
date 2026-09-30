from Executive_Drive.CognitiveLoop.perception import Perceptor
from Executive_Drive.CognitiveLoop.types import Observation
from Executive_Drive.WorldModel import Planner, ValueSystem, WorldModel, build_pfc_loop, make_reward_fn

from .conftest import ACTIONS, REWARDS


def _decision_for(memory, goal_tree, horizon):
    wm = WorldModel(memory)
    vs = ValueSystem()
    reward_fn = make_reward_fn(goal_tree, REWARDS, step_cost=-0.05)
    planner = Planner(wm, vs, goal_tree, reward_fn, actions=ACTIONS, horizon=horizon)
    percept = Perceptor(memory).perceive(Observation(situation="start"))
    return planner.decide(percept, None, ACTIONS)


def test_myopic_agent_grabs_the_treat(seeded_memory, goal_tree):
    # Horizon 1 = no foresight: it takes the immediate +1 treat.
    decision = _decision_for(seeded_memory, goal_tree, horizon=1)
    assert decision.action == "grab"


def test_planning_agent_walks_to_the_goal(seeded_memory, goal_tree):
    # Horizon 4 = inhibitory control: it foregoes the treat for the +10 goal.
    decision = _decision_for(seeded_memory, goal_tree, horizon=4)
    assert decision.action == "walk"
    assert decision.predicted_outcome == "p1"


def test_pfc_loop_reaches_goal_and_learns_value(seeded_memory, effector, goal_tree):
    loop, planner, value, world_model, reward_fn = build_pfc_loop(
        seeded_memory, effector, ACTIONS, goal_tree, rewards=REWARDS, horizon=4
    )

    def episode():
        state = "start"
        reached = False
        for _ in range(10):
            cycle = loop.tick(Observation(situation=state))
            state = cycle.result.outcome
            if state == "goal":
                reached = True
                break
        return reached

    # First episode: planning alone gets us to the goal.
    assert episode() is True
    assert goal_tree.all_achieved() is True

    # TD value propagates one step per episode, so run several to let the goal
    # reward flow back to 'start', resetting achievement between runs.
    for _ in range(6):
        for g in goal_tree.leaves():
            g.achieved = False
        episode()

    # 'walk' from start is now clearly valued above the never-chosen 'grab'.
    assert value.q("start", "walk") > 0.0
    assert value.q("start", "walk") > value.q("start", "grab")


def test_value_learning_lowers_rpe_over_episodes(seeded_memory, effector, goal_tree):
    loop, planner, value, world_model, reward_fn = build_pfc_loop(
        seeded_memory, effector, ACTIONS, goal_tree, rewards=REWARDS, horizon=4
    )
    reflector = loop.reflector

    def run_episode():
        state = "start"
        for _ in range(10):
            cycle = loop.tick(Observation(situation=state))
            state = cycle.result.outcome
            if state in ("goal", "dead"):
                break
        # reset achievement so we can re-run the same episode
        for g in goal_tree.leaves():
            g.achieved = False

    run_episode()
    first_rpe = abs(reflector.last_rpe)
    for _ in range(6):
        run_episode()
    later_rpe = abs(reflector.last_rpe)
    assert later_rpe <= first_rpe   # predictions of reward improve with experience
