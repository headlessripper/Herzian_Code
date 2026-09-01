"""Verifies the intent→inhibition→route decision (the heart of Brain.think's new
gating) without booting the GUI/audio. Uses the pure Cognition units."""

from Cognition.intent import IntentGate, InhibitionControl, route
from mind import CommandRouter


def test_action_routes_to_act():
    assert route(IntentGate().classify("open notepad"), InhibitionControl())[0] == "act"


def test_destructive_routes_to_refuse():
    mode, reason = route(IntentGate().classify("delete all files"), InhibitionControl())
    assert mode == "refuse" and reason


def test_plain_talk_routes_to_converse():
    assert route(IntentGate().classify("what do you dream about?"), InhibitionControl())[0] == "converse"


def test_gated_actions_route_deterministically():
    """remember_this/recall/suspend must resolve via the deterministic router
    (never fall through to the LLM/Planner, which could pick an ungated action
    like clear_memory or exit) — closes the act-branch inhibition bypass."""
    r = CommandRouter()
    r.add_pattern(r"^\s*remember\s+(?:that\s+)?.+$", "remember_this")
    r.add_pattern(r"^\s*(?:what\s+do\s+you\s+(?:know|remember)\s+about|recall)\s+.+$", "recall")
    r.add_pattern(r"^\s*(?:suspend|go\s+to\s+sleep|stand\s+by)\s*$", "suspend")
    assert r.route("remember that I like pizza") == "remember_this"
    assert r.route("what do you know about dogs") == "recall"
    assert r.route("suspend") == "suspend"
    # plain conversation must NOT resolve to any action
    assert r.route("how are you today") is None
    assert r.route("i think cats are wonderful") is None
