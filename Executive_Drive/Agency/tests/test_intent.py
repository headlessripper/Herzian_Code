from Executive_Drive.Agency.intent import IntentGate, InhibitionControl, route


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


def test_open_phrasal_verb_is_conversation():
    g = IntentGate()
    for line in ["open up about my feelings", "start talking about my day",
                 "launch into a story about my childhood"]:
        assert g.classify(line).is_action is False


def test_open_known_app_still_acts():
    it = IntentGate().classify("open notepad")
    assert it.is_action and it.action == "open_app" and it.args == "notepad"


def test_compound_destructive_open_not_acted():
    mode, _ = route(IntentGate().classify("open cmd and kill explorer.exe"), InhibitionControl())
    assert mode != "act"   # not launched: unknown app -> conversation (or refused)


def test_action_verbs_have_coverage():
    g = IntentGate()
    assert g.classify("remember that I like pizza").action == "remember_this"
    assert g.classify("suspend").action == "suspend"


def test_recall_questions_are_conversation():
    """Recall is a conversational reflex, not a chosen action. 'What do you
    remember/know about X' and 'recall X' must stay in the conversation path —
    where the MemoryController's relevance gate and gist framing compose a single
    grounded reply instead of routing to the action path's raw-transcript dump."""
    g, inh = IntentGate(), InhibitionControl()
    for line in ["what do you remember about cars?",
                 "what do you know about dogs",
                 "recall the meeting we had"]:
        it = g.classify(line)
        assert it.is_action is False, f"{line!r} should be conversation, not an action"
        assert route(it, inh)[0] == "converse"
