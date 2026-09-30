from Executive_Drive.CognitiveLoop import (
    ActionResult,
    Decision,
    Effector,
    Goal,
    HeuristicReasoner,
    Observation,
    Perceptor,
    Reflector,
    WorkingMemory,
)


# ---- working memory -------------------------------------------------------
def test_working_memory_is_bounded():
    wm = WorkingMemory(capacity=3)
    for i in range(5):
        wm.add(i)
    contents = wm.contents()
    assert len(contents) == 3
    assert contents[0] == 4  # most recent first


def test_working_memory_orders_goals_by_priority():
    wm = WorkingMemory()
    wm.set_goals([Goal("low", 0.1), Goal("high", 0.9)])
    assert wm.top_goal().description == "high"


# ---- effector -------------------------------------------------------------
def test_effector_runs_registered_tool():
    eff = Effector()
    eff.register("greet", lambda obs: ActionResult(outcome="hello"))
    res = eff.execute("greet", Observation(situation="x"))
    assert res.outcome == "hello" and res.success


def test_effector_unknown_action_fails_gracefully():
    eff = Effector()
    res = eff.execute("nope", Observation(situation="x"))
    assert res.success is False
    assert res.outcome == "unknown_action"


# ---- perception -----------------------------------------------------------
def test_perceptor_surprise_drops_with_familiarity(memory):
    p = Perceptor(memory)
    novel = p.perceive(Observation(situation="thunderstorm"))
    assert novel.surprise == 1.0  # never seen -> fully surprising

    # Give the situation some learned associations, then re-perceive.
    memory.relate("thunderstorm", "brings", "rain", weight_delta=5.0)
    familiar = p.perceive(Observation(situation="thunderstorm"))
    assert familiar.surprise < novel.surprise
    assert familiar.expected == "rain"


# ---- reasoning ------------------------------------------------------------
def test_reasoner_predicts_strongest_learned_outcome(memory):
    memory.relate("cloudy", "check", "rain", weight_delta=3.0)
    memory.relate("cloudy", "check", "dry", weight_delta=1.0)
    r = HeuristicReasoner(memory)
    outcome, conf = r.predict_outcome("cloudy", "check")
    assert outcome == "rain"
    assert 0.7 < conf <= 0.8  # 3 / (3+1)


def test_reasoner_uses_policy_for_action_choice(memory):
    picked = {}
    def policy(percept, actions):
        picked["actions"] = actions
        return actions[-1]
    r = HeuristicReasoner(memory, policy=policy)
    from Executive_Drive.CognitiveLoop import Percept
    percept = Percept(observation=Observation(situation="s"), situation="s",
                      expected=None, surprise=1.0)
    decision = r.decide(percept, WorkingMemory(), ["a", "b", "c"])
    assert decision.action == "c"


# ---- reflection -----------------------------------------------------------
def test_reflector_first_experience_is_maximal_error(memory):
    ref = Reflector(memory)
    from Executive_Drive.CognitiveLoop import Percept
    percept = Percept(observation=Observation(situation="cloudy"), situation="cloudy",
                      expected=None, surprise=1.0)
    decision = Decision(action="check", predicted_outcome=None, confidence=0.0)
    err = ref.reflect(percept, decision, ActionResult(outcome="rain"))
    assert err.magnitude == 1.0
    # and it learned the association
    assert memory.neighbors("cloudy", relation="check")[0][0] == "rain"


def test_reflector_error_falls_with_repetition(memory):
    ref = Reflector(memory)
    from Executive_Drive.CognitiveLoop import Percept
    percept = Percept(observation=Observation(situation="cloudy"), situation="cloudy",
                      expected=None, surprise=1.0)
    decision = Decision(action="check", predicted_outcome="rain", confidence=1.0)

    errors = []
    for _ in range(5):
        err = ref.reflect(percept, decision, ActionResult(outcome="rain"))
        errors.append(err.magnitude)

    assert errors[0] == 1.0
    assert errors[-1] < errors[0]
    assert errors[-1] < 0.2  # confident prediction after repetition
