"""Verifies the intent→inhibition→route decision (the heart of Brain.think's new
gating) without booting the GUI/audio. Uses the pure Cognition units."""

from Cognition.intent import IntentGate, InhibitionControl, route


def test_action_routes_to_act():
    assert route(IntentGate().classify("open notepad"), InhibitionControl())[0] == "act"


def test_destructive_routes_to_refuse():
    mode, reason = route(IntentGate().classify("delete all files"), InhibitionControl())
    assert mode == "refuse" and reason


def test_plain_talk_routes_to_converse():
    assert route(IntentGate().classify("what do you dream about?"), InhibitionControl())[0] == "converse"
