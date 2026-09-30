"""Verifies the intent→inhibition→route decision (the heart of Brain.think's new
gating) without booting the GUI/audio. Uses the pure Cognition units."""

from Executive_Drive.Agency.intent import IntentGate, InhibitionControl, route
from Core.mind import CommandRouter


def test_action_routes_to_act():
    assert route(IntentGate().classify("open notepad"), InhibitionControl())[0] == "act"


def test_destructive_routes_to_refuse():
    mode, reason = route(IntentGate().classify("delete all files"), InhibitionControl())
    assert mode == "refuse" and reason


def test_plain_talk_routes_to_converse():
    assert route(IntentGate().classify("what do you dream about?"), InhibitionControl())[0] == "converse"


def test_gated_actions_route_deterministically():
    """remember_this/suspend must resolve via the deterministic router (never fall
    through to the LLM/Planner, which could pick an ungated action like
    clear_memory or exit) closes the act-branch inhibition bypass. Recall is not
    an action; it stays in the conversation path."""
    r = CommandRouter()
    r.add_pattern(r"^\s*remember\s+(?:that\s+)?.+$", "remember_this")
    r.add_pattern(r"^\s*(?:suspend|go\s+to\s+sleep|stand\s+by)\s*$", "suspend")
    assert r.route("remember that I like pizza") == "remember_this"
    assert r.route("suspend") == "suspend"
    # recall questions and plain conversation must NOT resolve to any action
    assert r.route("what do you know about dogs") is None
    assert r.route("how are you today") is None
    assert r.route("i think cats are wonderful") is None
