from Cognition.intent import IntentGate, InhibitionControl, route


def test_open_app_intent():
    it = IntentGate().classify("open notepad")
    assert it.is_action and it.action == "open_app" and it.args == "notepad"


def test_web_search_intent():
    it = IntentGate().classify("search for black holes")
    assert it.is_action and it.action == "web_search" and "black holes" in it.args


def test_reminder_intent():
    it = IntentGate().classify("remind me to call mom at 5pm")
    assert it.is_action and it.action == "set_reminder"
    assert "call mom" in it.args


def test_conversation_is_not_action():
    for line in ["how are you?", "i think cats are wonderful", "tell me about the sea"]:
        assert IntentGate().classify(line).is_action is False


def test_precision_no_false_open():
    # "open up about" must NOT trigger open_app
    assert IntentGate().classify("i want to open up about something").is_action is False


def test_inhibition_denies_destructive():
    gate, inh = IntentGate(), InhibitionControl()
    v = inh.review(gate.classify("delete all my files"))
    assert v.allow is False and v.reason


def test_inhibition_allows_safe():
    gate, inh = IntentGate(), InhibitionControl()
    assert inh.review(gate.classify("search for python tutorials")).allow is True


def test_route_modes():
    gate, inh = IntentGate(), InhibitionControl()
    assert route(gate.classify("open notepad"), inh)[0] == "act"
    assert route(gate.classify("delete everything now"), inh)[0] == "refuse"
    assert route(gate.classify("what's your favorite color?"), inh)[0] == "converse"
