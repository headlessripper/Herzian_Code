import json

from Memory_Drive.Reading.web import FixtureSearcher, WikipediaSearcher


def test_wikipedia_search_and_text_go_through_fetch_json():
    calls = []

    def fetch(url, params):
        calls.append((url, dict(params)))
        if params.get("list") == "search":
            return {"query": {"search": [{"pageid": 42, "title": "Tidal locking"},
                                         {"title": "no id"}]}}
        return {"query": {"pages": {"42": {"extract": "The Moon is tidally locked."}}}}

    s = WikipediaSearcher(fetch, lang="en")
    items = s.search("moon same side", 3)
    assert [(i.id, i.title) for i in items] == [("wikipedia:42", "Tidal locking")]
    assert s.text(items[0]) == "The Moon is tidally locked."
    assert all(u == "https://en.wikipedia.org/w/api.php" for u, _ in calls)
    assert calls[0][1]["srsearch"] == "moon same side" and calls[1][1]["pageids"] == "42"


def test_wikipedia_tolerates_empty_or_odd_responses():
    s = WikipediaSearcher(lambda u, p: {}, lang="en")
    assert s.search("x", 3) == []


def test_fixture_matches_keywords(tmp_path):
    p = tmp_path / "f.json"
    p.write_text(json.dumps({"pages": [
        {"title": "Tidal locking", "keywords": ["tidal", "moon"], "text": "Locked."},
        {"title": "Bees", "keywords": ["bee"], "text": "Buzz."}]}), encoding="utf-8")
    s = FixtureSearcher(str(p))
    items = s.search("Why does the Moon show one side?", 3)
    assert [i.title for i in items] == ["Tidal locking"]
    assert s.text(items[0]) == "Locked."
    assert FixtureSearcher(str(tmp_path / "missing.json")).search("moon", 3) == []


def test_browser_searcher_returns_web_results_and_reads_the_page():
    from Memory_Drive.Reading.web import BrowserSearcher
    seen = []
    s = BrowserSearcher(lambda q: [{"title": "Octopus - facts", "url": "https://ex.org/octo", "snippet": "eight arms"},
                                   {"title": "", "url": "https://ex.org/blank", "snippet": ""}],
                        lambda url: seen.append(url) or "Octopuses have three hearts.")
    items = s.search("how many hearts does an octopus have", 5)
    assert [i.title for i in items] == ["Octopus - facts"]
    assert s.text(items[0]) == "Octopuses have three hearts." and seen == ["https://ex.org/octo"]


def test_browser_searcher_survives_a_dead_browser():
    from Memory_Drive.Reading.web import BrowserSearcher
    def boom(*_):
        raise RuntimeError("browser closed")
    s = BrowserSearcher(boom, boom)
    assert s.search("x", 3) == []


def test_the_mind_reaches_its_own_browser_for_lookups(monkeypatch):
    import Core.Alpha as A
    import Executive_Drive.Pilot.pilot as pilot
    from Memory_Drive.Reading.web import BrowserSearcher
    monkeypatch.setattr(pilot, "find_browser", lambda: "")
    monkeypatch.setattr(pilot, "http_search", lambda q, n=10: [{"title": "T", "url": "https://ex.org/t", "snippet": ""}])
    s = A._browser_searcher()
    assert isinstance(s, BrowserSearcher)
    assert [i.title for i in s.search("anything", 3)] == ["T"]
