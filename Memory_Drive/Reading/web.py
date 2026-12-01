"""Reading from the web (Phase 8b): search, then read an article as plain text.

Every request goes through an injected `fetch_json` (the egress policy), so a
searcher can never reach the network on its own."""
from __future__ import annotations

import json
from typing import Protocol

from Core.config import setting

from .sources import SourceItem

LANG = setting("ALPHA_LOOKUP_LANG", "en", "Wikipedia language edition Alpha looks things up in.")


class Searcher(Protocol):
    def search(self, query: str, limit: int) -> list[SourceItem]: ...
    def text(self, item: SourceItem) -> str: ...


class WikipediaSearcher:
    def __init__(self, fetch_json, lang: str = LANG):
        self.fetch_json = fetch_json
        self.api = f"https://{lang}.wikipedia.org/w/api.php"

    def search(self, query: str, limit: int) -> list[SourceItem]:
        data = self.fetch_json(self.api, {"action": "query", "list": "search", "srsearch": query,
                                          "srlimit": limit, "format": "json"}) or {}
        hits = (data.get("query") or {}).get("search") or []
        out = []
        for h in hits:
            if isinstance(h, dict) and "pageid" in h:
                title = str(h.get("title", ""))
                out.append(SourceItem(f"wikipedia:{h['pageid']}", title, title))
        return out[:limit]

    def text(self, item: SourceItem) -> str:
        pageid = item.id.split(":", 1)[1]
        data = self.fetch_json(self.api, {"action": "query", "prop": "extracts", "explaintext": 1,
                                          "pageids": pageid, "format": "json"}) or {}
        pages = (data.get("query") or {}).get("pages") or {}
        page = pages.get(pageid) or (next(iter(pages.values()), {}) if pages else {})
        return str(page.get("extract") or "")


class BrowserSearcher:
    """The whole web, the way a person searches it: results from a search engine, then the page itself read in Alpha's
    own browser. `search_rows(query) -> [{title, url, snippet}]` and `read_url(url) -> text` are injected (Core wires
    them to Herzian Code's browser), so this never reaches the network on its own. The inquirer has already checked the
    query (privacy) and the hourly budget before it gets here."""

    def __init__(self, search_rows, read_url):
        self.search_rows, self.read_url = search_rows, read_url

    def search(self, query: str, limit: int) -> list[SourceItem]:
        try:
            rows = self.search_rows(query) or []
        except Exception:
            return []
        out = []
        for r in rows:
            title, url = str(r.get("title") or "").strip(), str(r.get("url") or "").strip()
            if title and url.startswith("http"):
                out.append(SourceItem(f"web:{url}", title, title))
        return out[:limit]

    def text(self, item: SourceItem) -> str:
        try:
            return str(self.read_url(item.id.split(":", 1)[1]) or "")
        except Exception:
            return ""


class FixtureSearcher:
    """Offline pages for tests and Proving Ground sandboxes:
    {"pages": [{"title", "keywords": [...], "text"}]}; a page matches when any
    keyword appears in the query."""

    def __init__(self, path: str):
        try:
            with open(path, encoding="utf-8") as f:
                self.pages = list(json.load(f).get("pages") or [])
        except (OSError, ValueError, AttributeError):
            self.pages = []

    def search(self, query: str, limit: int) -> list[SourceItem]:
        q = (query or "").lower()
        out = []
        for i, p in enumerate(self.pages):
            if any(str(k).lower() in q for k in p.get("keywords") or [] if str(k)):
                title = str(p.get("title", ""))
                out.append(SourceItem(f"fixture:{i}", title, title))
        return out[:limit]

    def text(self, item: SourceItem) -> str:
        return str(self.pages[int(item.id.split(":", 1)[1])].get("text") or "")
