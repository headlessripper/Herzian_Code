"""
Wiring push a personality into the already-built cognitive loop.

This is the payoff of temperament: the same AlphaMind, given two different
identities, will learn value at a different rate, discount the future
differently, and plan to a different depth. Call this AFTER mind.build() so the
Planner and ValueSystem exist.

Kept out of mind.py so Identity stays an optional layer the loop runs fine
without a self; giving it one changes how it thinks.
"""

from __future__ import annotations


def apply_to_mind(identity, mind) -> None:
    """Tune a built AlphaMind's value system, planner and memory to a persona."""
    t = identity.temperament

    # Dopamine/value learning: how fast value updates, how much the future counts.
    value = getattr(mind, "value", None)
    if value is not None:
        if hasattr(value, "alpha"):
            value.alpha = t.learning_rate
        if hasattr(value, "gamma"):
            value.gamma = t.discount

    # Prefrontal planning: lookahead depth and discounting.
    planner = getattr(mind, "planner", None)
    if planner is not None:
        if hasattr(planner, "gamma"):
            planner.gamma = t.discount
        if hasattr(planner, "horizon"):
            planner.horizon = t.planning_horizon

    # Action selection: give the LLM reasoner this individual's persona so *what*
    # it chooses to do not only how it phrases a reply reflects its character.
    reasoner = getattr(mind, "llm_reasoner", None)
    if reasoner is not None and hasattr(reasoner, "persona"):
        try:
            reasoner.persona = identity.system_prompt()
        except Exception:
            pass

    # Emotional set-point: how hard feelings swing and where they rest are part
    # of temperament. Lazy import so Identity doesn't hard-depend on Affect.
    affect = getattr(mind, "affect", None)
    if affect is not None and hasattr(affect, "configure"):
        try:
            from Emotion_Drive.Affect import arousal_baseline_from_traits, mood_baseline_from_traits
            affect.configure(
                reward_sensitivity=t.reward_sensitivity,
                threat_sensitivity=t.threat_sensitivity,
                mood_baseline=mood_baseline_from_traits(identity.traits),
                arousal_baseline=arousal_baseline_from_traits(identity.traits),
            )
        except Exception:
            pass

    # Stash the identity and its knobs on the mind so the reasoner/response layer
    # can speak in-character and callers can read memory retention, exploration,
    # and reward/threat sensitivity.
    mind.identity = identity
    mind.temperament = t
