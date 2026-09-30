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
