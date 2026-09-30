from Core import Alpha


def _brain():
    b = Alpha.Brain.__new__(Alpha.Brain)   # skip __init__ (no model load)
    b.speak_aloud = False
    b._reply_buffer = None
    return b


def _capture():
    events = []
    Alpha.set_event_sink(lambda name, value: events.append((name, value)))
    return events


def teardown_function():
    Alpha.set_event_sink(None)


def test_say_on_a_browser_turn_emits_reply_done_not_said():
    b = _brain()
    b._reply_buffer = []          # a browser turn is in flight
    events = _capture()
    b.say("the final answer")
    names = [n for n, _ in events]
    assert ("reply_done", "the final answer") in events
    assert "said" not in names
    assert b._reply_buffer == ["the final answer"]   # still captured for the return value


def test_say_on_a_background_line_emits_said_not_reply_done():
    b = _brain()
    b._reply_buffer = None        # no browser turn (a spontaneous musing)
    events = _capture()
    b.say("a passing thought")
    names = [n for n, _ in events]
    assert ("said", "a passing thought") in events
    assert "reply_done" not in names


def test_say_ignores_empty_text():
    b = _brain()
    b._reply_buffer = []
    events = _capture()
    b.say("")
    assert events == []
