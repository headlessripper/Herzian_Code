"""The Models page's logs: network lines never carry a query string, channels read like the runner's log."""
from herzian import logbook


def test_channels_read_from_a_cursor():
    ch = logbook.Channel(3)
    for i in range(5):
        ch.add(f"line {i}")
    r = ch.read(0)
    assert [l.split(" ", 1)[1] for l in r["lines"]] == ["line 2", "line 3", "line 4"] and r["next"] == 5
    assert ch.read(4)["lines"][0].endswith("line 4")


def test_network_lines_drop_the_query():
    assert logbook.safe_url("https://x.example/v1/models?key=SECRET") == "https://x.example/v1/models?…"
    before = logbook.BOOK["network"].n
    logbook.net("GET", "https://x.example/a?token=abc", 200, 12.0)
    line = logbook.read("network", before)["lines"][-1]
    assert "abc" not in line and "200" in line and "/a?…" in line


def test_unknown_channel_is_refused():
    try:
        logbook.read("nope")
    except ValueError:
        return
    raise AssertionError("expected ValueError")
