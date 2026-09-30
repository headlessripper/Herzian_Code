from Executive_Drive.CognitiveLoop import (
    ActionResult,
    CognitiveLoop,
    Effector,
    Observation,
)


def make_loop(memory, world):
    """A loop whose single action 'observe' asks the mutable `world` dict what
    outcome the current situation produces."""
    eff = Effector()
    eff.register(
        "observe",
        lambda obs: ActionResult(outcome=world[obs.situation]),
    )
    return CognitiveLoop(memory, eff)


def test_tick_returns_full_cycle(memory):
    loop = make_loop(memory, {"cloudy": "rain"})
    cycle = loop.tick(Observation(situation="cloudy"))
    assert cycle.percept.situation == "cloudy"
    assert cycle.decision.action == "observe"
    assert cycle.result.outcome == "rain"
    assert cycle.error.magnitude == 1.0  # first time is fully surprising


def test_loop_learns_to_predict(memory):
    world = {"cloudy": "rain"}
    loop = make_loop(memory, world)
    obs = [Observation(situation="cloudy") for _ in range(6)]
    cycles = loop.run_stream(obs)
    errors = [c.error.magnitude for c in cycles]
    # Error should fall as the situation->outcome association is learned.
    assert errors[0] == 1.0
    assert errors[-1] < 0.2
    # Later ticks should also be forecasting correctly.
    assert cycles[-1].decision.predicted_outcome == "rain"


def test_prediction_error_spikes_when_world_changes(memory):
    world = {"cloudy": "rain"}
    loop = make_loop(memory, world)

    # Learn the stable regime.
    loop.run_stream([Observation(situation="cloudy") for _ in range(6)])
    settled = loop.average_error(last_n=2)
    assert settled < 0.2

    # The world flips: cloudy now yields 'snow'.
    world["cloudy"] = "snow"
    spike_cycle = loop.tick(Observation(situation="cloudy"))
    assert spike_cycle.error.surprising()  # big prediction error on the change

    # It re-learns the new regime and error falls again.
    loop.run_stream([Observation(situation="cloudy") for _ in range(6)])
    assert loop.average_error(last_n=2) < 0.3
    assert loop.history[-1].decision.predicted_outcome == "snow"


def test_novel_situations_stay_surprising_until_learned(memory):
    world = {"a": "x", "b": "y"}
    loop = make_loop(memory, world)
    first_a = loop.tick(Observation(situation="a"))
    first_b = loop.tick(Observation(situation="b"))
    assert first_a.percept.surprise == 1.0
    assert first_b.percept.surprise == 1.0

    # After experience, the same situation is less surprising.
    loop.tick(Observation(situation="a"))
    later_a = loop.tick(Observation(situation="a"))
    assert later_a.percept.surprise < 1.0
