from Executive_Drive.Agency.actions import open_app, web_search, parse_delay, schedule_reminder


def test_open_app_calls_launcher():
    calls = []
    out = open_app("notepad", launcher=lambda n: calls.append(n))
    assert calls == ["notepad"] and out == "opened_app"


def test_open_app_fails_soft():
    def boom(n): raise OSError("no such app")
    assert open_app("nope", launcher=boom) == "open_app_error"


def test_web_search_builds_url():
    opened = []
    out = web_search("black holes", opener=lambda u: opened.append(u))
    assert out == "searched" and opened and "black+holes" in opened[0] and opened[0].startswith("https://")


def test_parse_delay_relative():
    assert parse_delay("in 10 minutes") == 600.0
    assert parse_delay("in 30 seconds") == 30.0


def test_parse_delay_unparseable():
    assert parse_delay("someday") is None


def test_schedule_reminder_fires():
    fired = []
    class FakeTimer:
        def __init__(self, delay, fn): self.delay = delay; self.fn = fn; self.daemon = False
        def start(self): self.fn()  # fire immediately for the test
    out = schedule_reminder("call mom", "in 10 minutes", speak=lambda m: fired.append(m),
                            timer_factory=FakeTimer)
    assert out == "reminder_set" and fired and "call mom" in fired[0]


def test_schedule_reminder_bad_time():
    out = schedule_reminder("x", "whenever", speak=lambda m: None, timer_factory=None)
    assert out == "reminder_time_unclear"


def test_parse_delay_non_string_is_none():
    assert parse_delay(12345) is None
    assert parse_delay(["in 5 minutes"]) is None


def test_schedule_reminder_non_string_when_is_soft():
    out = schedule_reminder("x", 12345, speak=lambda m: None, timer_factory=None)
    assert out == "reminder_time_unclear"   # no exception raised
