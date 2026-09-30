# Phase 8b Web Learning Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Alpha looks things up on Wikipedia by itself (curiosity, unanswered questions, follow-ups), off by default, and learns what it finds through 8a's Grounder.

**Architecture:** A `Searcher` seam (`WikipediaSearcher`, `FixtureSearcher`) in `Memory_Drive/Reading/web.py`; an `Executive_Drive/Inquiry/` package (egress policy, persisted inquiry queue, inquirer). The workspace records curiosity into the queue; the Brain resolves one due inquiry per idle moment. A live toggle in the chat header and console.

**Tech Stack:** Python 3.11, SQLite, httpx (already a dependency), Flask, 8a's `Grounder`/`chunk`.

Spec: `docs/superpowers/specs/2026-09-30-phase-8b-web-learning-design.md`

## Global Constraints

- Settings use the `ALPHA_LOOKUP_*` prefix (`ALPHA_WEB_*` belongs to the chat server) via `Core.config.setting`; run `.venv/Scripts/python -m Core.config sync` after adding them.
- Off by default (`ALPHA_LOOKUP_ENABLED=false`); every HTTP request re-checks `enabled` and the host allowlist.
- No test and no Proving Ground sandbox ever reaches the network.
- Fail-soft: lookups never raise into a turn, the idle loop or a request.
- Seams byte-identical: `inquiry=None` in the workspace changes nothing.
- Run tests with `.venv/Scripts/python -m pytest -q -p no:cacheprovider <paths>`; never import from the bare `tests` package in a test (it is shadowed in the full run).

---

### Task 1: Searchers (`Memory_Drive/Reading/web.py`)

**Files:** Create `Memory_Drive/Reading/web.py`; Test `Memory_Drive/Reading/tests/test_web.py`.

**Interfaces:** Produces `Searcher` protocol; `WikipediaSearcher(fetch_json, lang=LANG)` with `search(query, limit) -> list[SourceItem]`, `text(item) -> str`; `FixtureSearcher(path)` with the same methods.

- [ ] **Step 1: Failing tests**

```python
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
```

- [ ] **Step 2: Run → FAIL (ModuleNotFoundError).**

- [ ] **Step 3: Implement**

```python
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
```

- [ ] **Step 4: Run → PASS. Commit** `feat(lookup): Wikipedia and fixture searchers behind a Searcher seam`

---

### Task 2: Egress policy (`Executive_Drive/Inquiry/egress.py`)

**Files:** Create `Executive_Drive/Inquiry/__init__.py` (exports added in Task 4), `Executive_Drive/Inquiry/egress.py`; Test `Executive_Drive/Inquiry/tests/__init__.py`, `Executive_Drive/Inquiry/tests/test_egress.py`.

**Interfaces:** Produces `EgressDenied`, `EgressPolicy(state_file, hosts=HOSTS, max_per_hour=MAX_PER_HOUR)` with `.enabled`, `.is_enabled()`, `.set_enabled(bool)`, `.allow_query(query, private_terms) -> (bool, str)`, `.begin_lookup(now=None) -> bool`, `.fetch_json(url, params=None) -> dict`; `private_terms(user_model, now=None) -> set[str]`.

- [ ] **Step 1: Failing tests**

```python
from types import SimpleNamespace

import pytest

from Executive_Drive.Inquiry import egress
from Executive_Drive.Inquiry.egress import EgressDenied, EgressPolicy, private_terms


def _pol(tmp_path, **kw):
    return EgressPolicy(str(tmp_path / "web.json"), **kw)


def test_off_by_default_and_toggle_persists(tmp_path):
    p = _pol(tmp_path)
    assert p.enabled is False
    p.set_enabled(True)
    assert _pol(tmp_path).enabled is True


def test_fetch_refuses_when_off_or_off_allowlist(tmp_path, monkeypatch):
    monkeypatch.setattr(egress, "_http_get", lambda *a, **k: pytest.fail("network touched"))
    p = _pol(tmp_path)
    with pytest.raises(EgressDenied):
        p.fetch_json("https://en.wikipedia.org/w/api.php")
    p.set_enabled(True)
    for url in ("https://evil.example.com/x", "http://en.wikipedia.org/w/api.php",
                "https://wikipedia.org.evil.com/x"):
        with pytest.raises(EgressDenied):
            p.fetch_json(url)


def test_fetch_enforces_size_and_returns_json(tmp_path, monkeypatch):
    seen = {}

    def fake_get(url, params, timeout, headers, follow_redirects):
        seen.update(headers=headers, follow=follow_redirects)
        body = seen.get("body", b'{"ok": 1}')
        return SimpleNamespace(content=body, raise_for_status=lambda: None,
                               json=lambda: {"ok": 1})

    monkeypatch.setattr(egress, "_http_get", fake_get)
    p = _pol(tmp_path)
    p.set_enabled(True)
    assert p.fetch_json("https://en.wikipedia.org/w/api.php", {"a": 1}) == {"ok": 1}
    assert "Alpha" in seen["headers"]["User-Agent"] and seen["follow"] is False
    monkeypatch.setattr(egress, "MAX_BYTES", 3)
    with pytest.raises(EgressDenied):
        p.fetch_json("https://en.wikipedia.org/w/api.php")


def test_rate_limit_per_hour(tmp_path):
    p = _pol(tmp_path, max_per_hour=2)
    assert p.begin_lookup(0) and p.begin_lookup(10)
    assert not p.begin_lookup(20)
    assert p.begin_lookup(3700)


def test_privacy_filter_blocks_name_and_proper_nouns_only(tmp_path):
    p = _pol(tmp_path)
    terms = {"samuel", "okafor", "enugu"}
    assert p.allow_query("how do beehives survive the dry season", terms) == (True, "")
    ok, why = p.allow_query("beekeeping in Enugu", terms)
    assert not ok and why
    assert not p.allow_query("Samuel Okafor beehives", terms)[0]
    assert not p.allow_query("   ", terms)[0]


def test_private_terms_from_user_model():
    um = SimpleNamespace(_live_facts=lambda now: [
        {"text": "Samuel Okafor", "kind": "name"},
        {"text": "Keeps three beehives on a farm in Enugu", "kind": "fact"}])
    assert private_terms(um) == {"samuel okafor", "samuel", "okafor", "enugu"}
    assert private_terms(None) == set()
```

- [ ] **Step 2: Run → FAIL.**

- [ ] **Step 3: Implement `egress.py`**

```python
"""The egress policy: the only door from Alpha's mind to the network.

Off unless the user turns it on; only allowed hosts; a timeout, a size cap and
no redirects; a per-hour budget; and a privacy filter on every query."""
from __future__ import annotations

import json
import logging
import re
import time
from urllib.parse import urlparse

from Core.config import setting

ENABLED = setting("ALPHA_LOOKUP_ENABLED", False,
                  "Let Alpha look things up on the web by itself (off keeps it fully offline).")
HOSTS = setting("ALPHA_LOOKUP_HOSTS", [".wikipedia.org"], "Host suffixes Alpha may contact to look things up.")
USER_AGENT = setting("ALPHA_LOOKUP_USER_AGENT",
                     "AlphaSyntheticMind/0.8 (https://github.com/headlessripper/Alpha_Project)",
                     "User-Agent sent with lookups (Wikimedia asks for a contact URL).")
TIMEOUT_S = setting("ALPHA_LOOKUP_TIMEOUT_S", 10.0, "Seconds before a lookup request gives up.")
MAX_BYTES = setting("ALPHA_LOOKUP_MAX_BYTES", 2000000, "Largest response a lookup accepts (bytes).")
MAX_PER_HOUR = setting("ALPHA_LOOKUP_MAX_PER_HOUR", 10, "Most lookups Alpha starts in an hour.")

log = logging.getLogger("alpha.lookup")


class EgressDenied(RuntimeError):
    """A request the policy refused to send."""


def _http_get(url, params, timeout, headers, follow_redirects):
    import httpx
    return httpx.get(url, params=params, timeout=timeout, headers=headers,
                     follow_redirects=follow_redirects)


class EgressPolicy:
    def __init__(self, state_file: str, hosts=HOSTS, max_per_hour: int = MAX_PER_HOUR):
        self.state_file = state_file
        self.hosts = [str(h).lower().lstrip(".") for h in hosts]
        self.max_per_hour = max_per_hour
        self._starts: list[float] = []
        self._enabled = bool(ENABLED)
        try:
            with open(state_file, encoding="utf-8") as f:
                self._enabled = bool(json.load(f).get("enabled", ENABLED))
        except (OSError, ValueError, AttributeError):
            pass

    @property
    def enabled(self) -> bool:
        return self._enabled

    def is_enabled(self) -> bool:
        return self._enabled

    def set_enabled(self, on: bool) -> None:
        self._enabled = bool(on)
        try:
            with open(self.state_file, "w", encoding="utf-8") as f:
                json.dump({"enabled": self._enabled}, f)
        except OSError as e:
            log.error("saving the web-learning switch failed: %s", e)

    def allow_query(self, query: str, private_terms=()) -> tuple[bool, str]:
        low = (query or "").strip().lower()
        if not low:
            return False, "empty query"
        for t in private_terms:
            t = str(t).strip().lower()
            if t and re.search(rf"\b{re.escape(t)}\b", low):
                return False, "it mentioned something personal"
        return True, ""

    def begin_lookup(self, now: float | None = None) -> bool:
        now = time.time() if now is None else now
        self._starts = [t for t in self._starts if now - t < 3600]
        if len(self._starts) >= self.max_per_hour:
            return False
        self._starts.append(now)
        return True

    def _host_ok(self, url: str) -> bool:
        p = urlparse(url)
        host = (p.hostname or "").lower()
        return p.scheme == "https" and any(host == h or host.endswith("." + h) for h in self.hosts)

    def fetch_json(self, url: str, params=None) -> dict:
        if not self._enabled:
            raise EgressDenied("web learning is off")
        if not self._host_ok(url):
            raise EgressDenied(f"host not allowed: {url}")
        r = _http_get(url, params, TIMEOUT_S, {"User-Agent": USER_AGENT}, False)
        if len(r.content) > MAX_BYTES:
            raise EgressDenied("response too large")
        r.raise_for_status()
        return r.json()


def private_terms(user_model, now: float | None = None) -> set[str]:
    """Words a query must never carry: the user's name(s) and the proper nouns
    in what Alpha knows about them. Topic words stay searchable."""
    try:
        facts = user_model._live_facts(time.time() if now is None else now)
    except Exception:
        return set()
    terms: set[str] = set()
    for rec in facts or []:
        text = str(rec.get("text") or "").strip()
        words = re.findall(r"[A-Za-z][A-Za-z'-]+", text)
        if rec.get("kind") == "name":
            terms.add(text.lower())
            terms.update(w.lower() for w in words)
        else:
            terms.update(w.lower() for w in words[1:] if w[0].isupper())
    terms.discard("")
    return terms
```

- [ ] **Step 4: Run → PASS. Commit** `feat(lookup): egress policy (switch, allowlist, size cap, rate limit, privacy filter)`

---

### Task 3: Inquiry queue (`Executive_Drive/Inquiry/queue.py`)

**Files:** Create `Executive_Drive/Inquiry/queue.py`; Test `Executive_Drive/Inquiry/tests/test_queue.py`.

**Interfaces:** Produces `Inquiry(id, subject, question, origin, depth, tries)`; `InquiryQueue(path, enabled=lambda: True)` with `add`, `curious`, `user_spoke`, `next_due`, `done`, `drop`, `retry`, `rows`, `close`; `SILENCE_S`.

- [ ] **Step 1: Failing tests**

```python
from Executive_Drive.Inquiry.queue import SILENCE_S, InquiryQueue


def _q(tmp_path, on=True):
    return InquiryQueue(str(tmp_path / "q.sqlite"), enabled=lambda: on)


def test_curiosity_is_due_now_and_unanswered_waits(tmp_path):
    q = _q(tmp_path)
    q.curious("tidal locking", now=100)
    q.curious("bees", "Do bees sleep?", awaiting=True, now=100)
    first = q.next_due(100)
    assert (first.subject, first.origin, first.question) == ("tidal locking", "curiosity",
                                                            "What is tidal locking?")
    q.done(first.id)
    assert q.next_due(100) is None
    assert q.next_due(100 + SILENCE_S).question == "Do bees sleep?"


def test_user_reply_cancels_only_unanswered(tmp_path):
    q = _q(tmp_path)
    q.curious("bees", "Do bees sleep?", awaiting=True, now=0)
    q.curious("tides", now=0)
    q.user_spoke(now=1)
    assert q.next_due(10_000).subject == "tides"
    assert {r["subject"]: r["status"] for r in q.rows()}["bees"] == "cancelled"


def test_recent_subjects_are_not_repeated(tmp_path):
    q = _q(tmp_path)
    assert q.add("Tides", "q", "curiosity", now=0) is not None
    assert q.add("tides", "q", "curiosity", now=60) is None
    assert q.add("tides", "q", "curiosity", now=8 * 86400) is not None


def test_retry_backs_off_then_drops(tmp_path):
    q = _q(tmp_path)
    i = q.add("x", "q", "curiosity", now=0)
    q.retry(i, now=0)
    assert q.next_due(60) is None and q.next_due(120).id == i
    q.retry(i, now=0)
    q.retry(i, now=0)
    assert q.next_due(10**9) is None
    assert q.rows()[0]["status"] == "dropped"


def test_lower_depth_first_and_disabled_is_a_no_op(tmp_path):
    q = _q(tmp_path)
    q.add("deep", "q", "follow_up", depth=1, now=0)
    q.add("shallow", "q", "curiosity", depth=0, now=5)
    assert q.next_due(10).subject == "shallow"
    off = InquiryQueue(str(tmp_path / "off.sqlite"), enabled=lambda: False)
    assert off.curious("anything") is None and off.next_due(10**9) is None
```

- [ ] **Step 2: Run → FAIL.**

- [ ] **Step 3: Implement `queue.py`**

```python
"""Open questions Alpha wants answered, persisted so they survive restarts.

Curiosity it kept to itself is due at once; a question it asked the user
waits for an answer and is cancelled when the user speaks; follow-ups raised
by what it learned queue behind the questions that raised them."""
from __future__ import annotations

import sqlite3
import threading
import time
from dataclasses import dataclass

from Core.config import setting

SILENCE_S = setting("ALPHA_LOOKUP_SILENCE_S", 120,
                    "Seconds Alpha waits for an answer to its question before looking it up itself.")
RECENT_DAYS = setting("ALPHA_LOOKUP_RECENT_DAYS", 7, "Days before Alpha looks up the same subject again.")
MAX_TRIES = setting("ALPHA_LOOKUP_MAX_TRIES", 3, "Failed lookups of one question before Alpha gives up on it.")


@dataclass
class Inquiry:
    id: int
    subject: str
    question: str
    origin: str      # curiosity | unanswered | follow_up
    depth: int
    tries: int


class InquiryQueue:
    def __init__(self, path: str, enabled=lambda: True):
        self.enabled = enabled
        self._lock = threading.Lock()
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.execute(
            "CREATE TABLE IF NOT EXISTS inquiries (id INTEGER PRIMARY KEY AUTOINCREMENT, "
            "subject TEXT NOT NULL, question TEXT NOT NULL, origin TEXT NOT NULL, "
            "depth INTEGER NOT NULL DEFAULT 0, status TEXT NOT NULL DEFAULT 'open', "
            "not_before REAL NOT NULL, tries INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL, "
            "updated REAL NOT NULL, note TEXT NOT NULL DEFAULT '')")
        self._db.commit()

    def _exec(self, sql, args=()):
        with self._lock:
            cur = self._db.execute(sql, args)
            self._db.commit()
            return cur

    def add(self, subject, question, origin, depth=0, delay_s=0, now=None):
        try:
            on = bool(self.enabled())
        except Exception:
            on = False
        subject = " ".join(str(subject or "").split())
        if not on or not subject:
            return None
        now = time.time() if now is None else now
        with self._lock:
            dup = self._db.execute(
                "SELECT 1 FROM inquiries WHERE lower(subject)=lower(?) AND status!='dropped' "
                "AND created>?", (subject, now - RECENT_DAYS * 86400)).fetchone()
            if dup:
                return None
            cur = self._db.execute(
                "INSERT INTO inquiries (subject, question, origin, depth, not_before, created, updated) "
                "VALUES (?, ?, ?, ?, ?, ?, ?)",
                (subject, str(question or f"What is {subject}?"), origin, depth, now + delay_s, now, now))
            self._db.commit()
            return cur.lastrowid

    def curious(self, subject, question=None, awaiting=False, now=None):
        """The workspace's seam: Alpha wondered about `subject` (and asked the
        user, if `awaiting`)."""
        if awaiting:
            return self.add(subject, question, "unanswered", delay_s=SILENCE_S, now=now)
        return self.add(subject, question, "curiosity", now=now)

    def user_spoke(self, now=None):
        self._exec("UPDATE inquiries SET status='cancelled', note='the user answered', updated=? "
                   "WHERE status='open' AND origin='unanswered'", (time.time() if now is None else now,))

    def next_due(self, now=None):
        now = time.time() if now is None else now
        with self._lock:
            row = self._db.execute(
                "SELECT id, subject, question, origin, depth, tries FROM inquiries "
                "WHERE status='open' AND not_before<=? ORDER BY depth, not_before, id LIMIT 1",
                (now,)).fetchone()
        return Inquiry(*row) if row else None

    def _close(self, inquiry_id, status, note):
        self._exec("UPDATE inquiries SET status=?, note=?, updated=? WHERE id=?",
                   (status, note, time.time(), inquiry_id))

    def done(self, inquiry_id, note=""):
        self._close(inquiry_id, "done", note)

    def drop(self, inquiry_id, note):
        self._close(inquiry_id, "dropped", note)

    def retry(self, inquiry_id, now=None):
        now = time.time() if now is None else now
        with self._lock:
            row = self._db.execute("SELECT tries FROM inquiries WHERE id=?", (inquiry_id,)).fetchone()
        tries = (row[0] if row else 0) + 1
        if tries >= MAX_TRIES:
            self._exec("UPDATE inquiries SET tries=? WHERE id=?", (tries, inquiry_id))
            self.drop(inquiry_id, "gave up after repeated failures")
        else:
            self._exec("UPDATE inquiries SET tries=?, not_before=?, updated=? WHERE id=?",
                       (tries, now + 60 * 2 ** tries, now, inquiry_id))

    def rows(self, limit=50):
        with self._lock:
            cur = self._db.execute(
                "SELECT subject, question, origin, depth, status, tries, created, updated, note "
                "FROM inquiries ORDER BY updated DESC, id DESC LIMIT ?", (limit,))
            names = [d[0] for d in cur.description]
            return [dict(zip(names, r)) for r in cur.fetchall()]

    def close(self):
        with self._lock:
            self._db.close()
```

Note: the retry test expects `next_due(60) is None and next_due(120)` after one retry (tries=1 → `not_before = 0 + 120`).

- [ ] **Step 4: Run → PASS. Commit** `feat(lookup): persisted inquiry queue (curiosity, unanswered, follow-ups)`

---

### Task 4: Inquirer (`Executive_Drive/Inquiry/inquirer.py`)

**Files:** Create `Executive_Drive/Inquiry/inquirer.py`; Modify `Executive_Drive/Inquiry/__init__.py`; Test `Executive_Drive/Inquiry/tests/test_inquirer.py`.

**Interfaces:** Consumes Tasks 1-3 and 8a's `chunk`/`Grounder`. Produces `Inquirer(llm, searcher, grounder, policy, queue).resolve(inq, private_terms=(), now=None, on_query=None) -> dict` with keys `status` (`off|rate_limited|private|no_results|learned|error`), `query`, `title`, `facts`, `followups`. Package exports `EgressDenied, EgressPolicy, Inquirer, Inquiry, InquiryQueue, private_terms`.

- [ ] **Step 1: Failing tests**

```python
import json

from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.Reading import Grounder
from Memory_Drive.Reading.web import FixtureSearcher
from Executive_Drive.Inquiry import EgressPolicy, Inquirer, InquiryQueue


class Cortex:
    def __init__(self, query="tidal locking moon", follow=None, facts=None):
        self.query, self.follow = query, follow or []
        self.facts = facts if facts is not None else ["The Moon is tidally locked to Earth."]

    def ask(self, prompt, system=None, **kw):
        return self.query

    def json(self, prompt, system=None, **kw):
        if "<passage>" in prompt:
            return {"concepts": ["tidal locking", "moon"], "facts": self.facts}
        return {"questions": self.follow}


def _setup(tmp_path, cortex, pages=None, on=True):
    fx = tmp_path / "fx.json"
    fx.write_text(json.dumps({"pages": pages if pages is not None else [
        {"title": "Tidal locking", "keywords": ["tidal"], "text": "The Moon is tidally locked."}]}),
        encoding="utf-8")
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    pol = EgressPolicy(str(tmp_path / "web.json"))
    pol.set_enabled(on)
    q = InquiryQueue(str(tmp_path / "q.sqlite"), enabled=pol.is_enabled)
    inq = Inquirer(cortex, FixtureSearcher(str(fx)), Grounder(cortex, mem), pol, q)
    return mem, pol, q, inq


def test_learns_from_the_first_result_and_queues_follow_ups(tmp_path):
    mem, pol, q, inq = _setup(tmp_path, Cortex(follow=["Is Mercury tidally locked?"]))
    q.curious("tidal locking", now=0)
    seen = []
    r = inq.resolve(q.next_due(0), now=0, on_query=seen.append)
    assert r["status"] == "learned" and r["title"] == "Tidal locking" and seen == ["tidal locking moon"]
    obs = [o.content for o in mem.storage.all_observations()]
    assert obs == ["(read in Wikipedia: Tidal locking) The Moon is tidally locked to Earth."]
    nxt = q.next_due(0)
    assert (nxt.origin, nxt.depth, nxt.question) == ("follow_up", 1, "Is Mercury tidally locked?")
    mem.close()


def test_follow_ups_stop_at_max_depth(tmp_path):
    from Executive_Drive.Inquiry.inquirer import MAX_DEPTH
    mem, pol, q, inq = _setup(tmp_path, Cortex(follow=["deeper?"]))
    i = q.add("tidal", "What is tidal locking?", "follow_up", depth=MAX_DEPTH, now=0)
    assert inq.resolve(q.next_due(0), now=0)["followups"] == []
    mem.close()


def test_off_rate_limited_private_and_no_results(tmp_path):
    mem, pol, q, inq = _setup(tmp_path, Cortex(query="Enugu beekeeping"))
    q.curious("beekeeping", now=0)
    item = q.next_due(0)
    pol.set_enabled(False)
    assert inq.resolve(item, now=0)["status"] == "off"
    pol.set_enabled(True)
    r = inq.resolve(item, private_terms={"enugu"}, now=0)
    assert r["status"] == "private" and q.next_due(0) is None      # dropped
    pol.max_per_hour = 0
    q.curious("tides", now=0)
    assert inq.resolve(q.next_due(0), now=0)["status"] == "rate_limited"
    mem.close()


def test_no_results_and_errors(tmp_path):
    mem, pol, q, inq = _setup(tmp_path, Cortex(query="nothing matches"))
    q.curious("void", now=0)
    assert inq.resolve(q.next_due(0), now=0)["status"] == "no_results"

    class Broken:
        def search(self, query, limit):
            raise ConnectionError("offline")

    inq.searcher = Broken()
    q.curious("tides", now=0)
    item = q.next_due(0)
    assert inq.resolve(item, now=0)["status"] == "error"
    assert q.next_due(0) is None and q.next_due(10_000).id == item.id   # retried later
    mem.close()


def test_query_is_cleaned_and_falls_back_to_the_subject(tmp_path):
    from Executive_Drive.Inquiry.inquirer import _clean_query
    assert _clean_query('Query: "tidal locking"\nextra', "x") == "tidal locking"
    assert _clean_query("", "moon") == "moon"
```

- [ ] **Step 2: Run → FAIL.**

- [ ] **Step 3: Implement `inquirer.py`**

```python
"""One lookup, start to finish: write a query, check it, search, read the best
article through the Grounder, and note what new questions it raises."""
from __future__ import annotations

import logging

from Core.config import setting
from Memory_Drive.Reading.reader import chunk

PASSAGES = setting("ALPHA_LOOKUP_PASSAGES", 3, "Passages of an article Alpha reads per lookup.")
MAX_DEPTH = setting("ALPHA_LOOKUP_MAX_DEPTH", 2, "How many follow-up questions deep a lookup may go.")
MAX_FOLLOWUPS = setting("ALPHA_LOOKUP_MAX_FOLLOWUPS", 2, "Follow-up questions one lookup may raise.")
QUERY_MAX_TOKENS = setting("ALPHA_LOOKUP_QUERY_MAX_TOKENS", 200,
                           "Token budget for writing a search query or follow-up questions.")
SEARCH_RESULTS = 3

log = logging.getLogger("alpha.lookup")

_QUERY_SYSTEM = ("You write web search queries. Reply with ONE short search query of at most 8 "
                 "words and nothing else. Never include names or personal details about anyone "
                 "in a conversation.")
_FOLLOW_SYSTEM = ("You just learned some facts. List up to 2 short questions these facts make "
                  "you want answered next, as JSON: {\"questions\": [...]}. An empty list is fine.")


def _clean_query(text, fallback):
    line = next((ln.strip() for ln in (text or "").splitlines() if ln.strip()), "")
    if line.lower().startswith("query:"):
        line = line[6:].strip()
    line = line.strip("\"'` ").strip()
    return (line or fallback)[:80]


class Inquirer:
    def __init__(self, llm, searcher, grounder, policy, queue):
        self.llm = llm
        self.searcher = searcher
        self.grounder = grounder
        self.policy = policy
        self.queue = queue

    def resolve(self, inq, private_terms=(), now=None, on_query=None) -> dict:
        out = {"status": "", "query": "", "title": "", "facts": [], "followups": []}
        if not self.policy.enabled:
            out["status"] = "off"
            return out
        if not self.policy.begin_lookup(now):
            out["status"] = "rate_limited"
            return out
        try:
            raw = self.llm.ask(f"Question: {inq.question}", system=_QUERY_SYSTEM,
                               max_tokens=QUERY_MAX_TOKENS, temperature=0.2)
        except Exception as e:
            log.error("writing a search query failed: %s", e)
            raw = ""
        query = out["query"] = _clean_query(raw, inq.subject)
        ok, why = self.policy.allow_query(query, private_terms)
        if not ok:
            self.queue.drop(inq.id, why)
            out["status"] = "private"
            return out
        if on_query is not None:
            on_query(query)
        try:
            results = self.searcher.search(query, SEARCH_RESULTS)
            if not results:
                self.queue.done(inq.id, "nothing found")
                out["status"] = "no_results"
                return out
            item = results[0]
            out["title"] = item.title
            text = self.searcher.text(item)
        except Exception as e:
            log.error("lookup failed: %s", e)
            self.queue.retry(inq.id, now)
            out["status"] = "error"
            return out
        facts = []
        for passage in chunk(text)[:PASSAGES]:
            try:
                facts += self.grounder.ground(passage, f"Wikipedia: {item.title}").facts
            except Exception as e:
                log.error("grounding a looked-up passage failed: %s", e)
        out["facts"] = facts
        if facts and inq.depth < MAX_DEPTH:
            out["followups"] = self._follow_ups(inq, facts, now)
        self.queue.done(inq.id, f"learned {len(facts)} facts from {item.title}")
        out["status"] = "learned" if facts else "no_results"
        return out

    def _follow_ups(self, inq, facts, now):
        try:
            raw = self.llm.json("New facts:\n" + "\n".join(f"- {f}" for f in facts),
                                system=_FOLLOW_SYSTEM, max_tokens=QUERY_MAX_TOKENS)
        except Exception as e:
            log.error("proposing follow-ups failed: %s", e)
            return []
        qs = raw.get("questions") if isinstance(raw, dict) else None
        added = []
        for q in (qs if isinstance(qs, list) else [])[:MAX_FOLLOWUPS]:
            if isinstance(q, str) and q.strip():
                q = " ".join(q.split())[:200]
                if self.queue.add(q, q, "follow_up", depth=inq.depth + 1, now=now) is not None:
                    added.append(q)
        return added
```

`__init__.py`:

```python
"""Phase 8b: Alpha looks things up by itself, through one guarded door."""
from .egress import EgressDenied, EgressPolicy, private_terms
from .inquirer import Inquirer
from .queue import Inquiry, InquiryQueue

__all__ = ["EgressDenied", "EgressPolicy", "Inquirer", "Inquiry", "InquiryQueue", "private_terms"]
```

- [ ] **Step 4: Run all `Executive_Drive/Inquiry` tests → PASS. Commit** `feat(lookup): inquirer resolves a question through search, grounding and follow-ups`

---

### Task 5: Drives + workspace seam

**Files:** Modify `Motivation_Drive/Drives/drives.py`, `Executive_Drive/Workspace/workspace.py`; Test `Executive_Drive/Inquiry/tests/test_curiosity_seam.py`.

**Interfaces:** Produces `Impulse.subject: str = ""`; `DriveSystem.spark_subject` property; `GlobalWorkspace(..., inquiry=None)`, `self.inquiry`, `_note_curiosity(subject, question=None, awaiting=False)`.

- [ ] **Step 1: Failing tests**

```python
from Memory_Drive.GraphMemory import GraphMemory
from Motivation_Drive.Drives.drives import DriveSystem, Impulse
from Executive_Drive.Workspace.workspace import GlobalWorkspace


class Spy:
    def __init__(self):
        self.calls, self.spoke = [], 0

    def curious(self, subject, question=None, awaiting=False):
        self.calls.append((subject, question, awaiting))

    def user_spoke(self):
        self.spoke += 1


class Drives:
    def __init__(self, imp=None, spark=None):
        self.imp, self.spark_subject = imp, spark

    def reflex(self):
        return self.imp


class LLM:
    def __init__(self, follow="Do tides ever stop?"):
        self.follow = follow

    def ask(self, prompt, system=None, **kw):
        return self.follow


def _ws(tmp_path, drives, llm=None):
    ws = GlobalWorkspace(llm=llm or LLM(), memory=GraphMemory(str(tmp_path / "m.sqlite")),
                         drives=drives, inquiry=Spy())
    return ws, ws.inquiry


def test_asked_question_waits_for_the_user(tmp_path):
    ws, spy = _ws(tmp_path, Drives(Impulse("curiosity", "seed", subject="tides")))
    out = ws._maybe_wonder("Tides are caused by the Moon.")
    assert out.endswith("Do tides ever stop?")
    assert spy.calls == [("tides", "Do tides ever stop?", True)]


def test_filtered_question_is_looked_up_at_once(tmp_path):
    ws, spy = _ws(tmp_path, Drives(Impulse("curiosity", "seed", subject="tides")), LLM(follow=""))
    ws._maybe_wonder("Tides are caused by the Moon.")
    assert spy.calls == [("tides", None, False)]


def test_spark_held_by_cooldown_is_looked_up(tmp_path):
    ws, spy = _ws(tmp_path, Drives(imp=None, spark="tidal locking"))
    ws._maybe_wonder("ok")
    assert spy.calls == [("tidal locking", None, False)]


def test_no_inquiry_seam_is_unchanged(tmp_path):
    ws = GlobalWorkspace(llm=LLM(), memory=GraphMemory(str(tmp_path / "m.sqlite")),
                         drives=Drives(Impulse("curiosity", "seed", subject="tides")))
    assert ws.inquiry is None
    assert ws._maybe_wonder("Tides.").endswith("Do tides ever stop?")


def test_reflex_carries_its_subject_and_spark_is_visible():
    d = DriveSystem()
    d.observe(novelty=1.0, interacted=True, subject="combustion")
    assert d.spark_subject == "combustion"
    imp = d.reflex(now=10**9)
    assert imp is not None and imp.subject == "combustion"


def test_a_new_turn_tells_the_queue_the_user_spoke(tmp_path):
    ws, spy = _ws(tmp_path, None)
    ws.process("hello there")
    assert spy.spoke == 1
```

- [ ] **Step 2: Run → FAIL.**

- [ ] **Step 3: `drives.py`**: `Impulse` becomes

```python
@dataclass
class Impulse:
    kind: str
    seed: str
    subject: str = ""
```
(check it is already a `@dataclass`; keep the decorator), `reflex()` returns `Impulse(kind="curiosity", seed=seed, subject=subject)`, and add to `DriveSystem`:

```python
    @property
    def spark_subject(self) -> str | None:
        """What sparked curiosity and has not been voiced yet (None if nothing)."""
        return self._spark_subject
```

- [ ] **Step 4: `workspace.py`**: add `inquiry=None` as the last `__init__` parameter and `self.inquiry = inquiry`; at the top of `process()` after the empty check:

```python
        if self.inquiry is not None:
            try:
                self.inquiry.user_spoke()        # any open question to the user is answered now
            except Exception as e:
                log.error("inquiry user_spoke failed: %s", e)
```
Replace `_maybe_wonder` with:

```python
    def _maybe_wonder(self, reply: str) -> str:
        """If this turn sparked genuine curiosity, append a brief, specific wondering --
        Alpha's reflex to a novel thing, in the same breath. Cooldown-gated inside the
        DriveSystem so it isn't every turn. With an inquiry queue wired, the wonder is
        also kept as a question to look up. Fails soft."""
        if self.drives is None:
            return reply
        imp = self.drives.reflex()
        if imp is None:
            self._note_curiosity(getattr(self.drives, "spark_subject", None))
            return reply
        subject = getattr(imp, "subject", "")
        try:
            follow = self.llm.ask(imp.seed, system=self._persona(), max_tokens=FOLLOWUP_MAX_TOKENS,
                                   temperature=FOLLOWUP_TEMPERATURE)
            follow = (follow or "").strip()
        except Exception as e:
            log.error("curiosity follow-up failed: %s", e)
            self._note_curiosity(subject)
            return reply
        if not follow or _too_similar(follow, reply) or _echoes_persona(follow, self.identity):
            self._note_curiosity(subject)
            return reply  # no stray / repeated / persona-reciting second line
        self._say_thought(f"(curious) {follow}")
        self._note_curiosity(subject, follow, awaiting=True)
        return f"{reply}\n\n{follow}"

    def _note_curiosity(self, subject, question=None, awaiting=False):
        """Keep a wonder as a question to look up (Phase 8b). No-op without a queue."""
        if self.inquiry is None or not subject:
            return
        try:
            self.inquiry.curious(subject, question, awaiting=awaiting)
        except Exception as e:
            log.error("inquiry note failed: %s", e)
```

- [ ] **Step 5: Run the new tests + `Motivation_Drive Executive_Drive tests` → PASS. Commit** `feat(lookup): the workspace keeps its wonders as questions to look up`

---

### Task 6: Brain wiring

**Files:** Modify `Core/Alpha.py`; Test `tests/test_lookup_wiring.py`.

**Interfaces:** Consumes Tasks 1-5. Produces `Brain.lookup_policy`, `Brain.inquiry_queue`, `Brain.inquirer`, `Brain._init_inquiry()`, `Brain.idle_once(now=None) -> dict`, `Brain._inquire(now=None) -> dict | None`, `"lookup"` in `ABLATABLE`, `LOOKUP_SHARE_COOLDOWN_S`.

- [ ] **Step 1: Failing tests**

```python
import threading
from types import SimpleNamespace

from Core import Alpha
from Executive_Drive.Inquiry import Inquiry


class Queue:
    def __init__(self, item):
        self.item = item

    def next_due(self, now):
        item, self.item = self.item, None
        return item


class Inquirer:
    def __init__(self, result):
        self.result, self.calls = result, []

    def resolve(self, inq, terms, now=None, on_query=None):
        self.calls.append(inq)
        if on_query:
            on_query(self.result.get("query", "q"))
        return self.result


def _brain(item, result, enabled=True):
    b = Alpha.Brain.__new__(Alpha.Brain)
    b.mind_lock = threading.RLock()
    b.lookup_policy = SimpleNamespace(enabled=enabled)
    b.inquiry_queue = Queue(item)
    b.inquirer = Inquirer(result)
    b.user_model = None
    b.reading = SimpleNamespace(read=lambda n: {"passages": n, "facts": 0, "failed": 0, "items_done": []})
    b.background, b.workspace, b._last_share = False, None, 0.0
    return b


ITEM = Inquiry(1, "tides", "What causes tides?", "curiosity", 0, 0)


def test_idle_prefers_a_due_lookup_over_reading():
    b = _brain(ITEM, {"status": "learned", "query": "tides", "title": "Tide", "facts": ["x"],
                      "followups": []})
    assert b.idle_once(now=0)["lookup"]["status"] == "learned"
    assert "read" in b.idle_once(now=0)              # queue empty now: reads instead


def test_idle_skips_lookups_when_web_learning_is_off():
    b = _brain(ITEM, {"status": "learned"}, enabled=False)
    assert "lookup" not in b.idle_once(now=0) and b.inquirer.calls == []


def test_ablated_lookup_builds_nothing():
    b = Alpha.Brain.__new__(Alpha.Brain)
    b.ablate, b.mind, b.workspace = frozenset({"lookup"}), SimpleNamespace(memory=object()), None
    b._init_inquiry()
    assert b.inquirer is None and b.inquiry_queue is None and "lookup" in Alpha.ABLATABLE


def test_share_is_rate_limited():
    said = []
    b = _brain(ITEM, {"status": "learned", "query": "tides", "title": "Tide", "facts": ["x"],
                      "followups": []})
    b.background, b.suspended, b.processing = True, False, False
    b.workspace = SimpleNamespace(self_initiate=lambda seed: "I looked up tides.")
    b.say = said.append
    b._share_lookup(ITEM, b.inquirer.result, now=10_000)
    b._share_lookup(ITEM, b.inquirer.result, now=10_001)
    assert said == ["I looked up tides."]
```

- [ ] **Step 2: Run → FAIL.**

- [ ] **Step 3: `Core/Alpha.py`**
  - setting near `READ_PER_IDLE`:
    ```python
    LOOKUP_SHARE_COOLDOWN_S = setting("ALPHA_LOOKUP_SHARE_COOLDOWN_S", 600,
                                      "Least seconds between Alpha mentioning things it looked up.")
    ```
  - `ABLATABLE = frozenset({"appraiser", "predictor", "affect", "graph_recall", "reading", "lookup"})`
  - in `__init__` after `self._init_reading()`: `self._init_inquiry()    # Phase 8b: looks things up by itself`
  - in `_spontaneity_loop` replace `self._read_idle()` with `self.idle_once()`
  - new methods after `_read_idle`:
    ```python
    def _init_inquiry(self):
        """Phase 8b: questions Alpha wonders about, looked up on the web in idle
        moments, only while the user has web learning switched on."""
        self.lookup_policy = self.inquiry_queue = self.inquirer = None
        self._last_share = 0.0
        if "lookup" in getattr(self, "ablate", frozenset()) or self.mind is None:
            return
        try:
            from Executive_Drive.Inquiry import EgressPolicy, Inquirer, InquiryQueue
            from Memory_Drive.Reading import Grounder
            from Memory_Drive.Reading.web import FixtureSearcher, WikipediaSearcher
            policy = EgressPolicy(state_path("web_learning.json"))
            queue = InquiryQueue(state_path("inquiries.sqlite"), enabled=policy.is_enabled)
            fixture = os.environ.get("ALPHA_LOOKUP_FIXTURE")   # tests and sandboxes: never the network
            searcher = FixtureSearcher(fixture) if fixture else WikipediaSearcher(policy.fetch_json)
            self.inquirer = Inquirer(LazyLLM(), searcher, Grounder(LazyLLM(), self.mind.memory),
                                     policy, queue)
            self.lookup_policy, self.inquiry_queue = policy, queue
            if getattr(self, "workspace", None) is not None:
                self.workspace.inquiry = queue
        except Exception as e:
            logging.error(f"Web learning unavailable: {e}")

    def idle_once(self, now=None):
        """One quiet moment: look up one due question, else read a little."""
        r = self._inquire(now)
        if r is not None:
            return {"lookup": r}
        read = self._read_idle()
        return {"read": read} if read is not None else {}

    def _inquire(self, now=None):
        policy = getattr(self, "lookup_policy", None)
        queue = getattr(self, "inquiry_queue", None)
        if policy is None or queue is None or not policy.enabled:
            return None
        import time as _time
        now = _time.time() if now is None else now
        inq = queue.next_due(now)
        if inq is None:
            return None
        from Executive_Drive.Inquiry import private_terms
        terms = private_terms(getattr(self, "user_model", None), now)
        with self.mind_lock:
            r = self.inquirer.resolve(inq, terms, now=now,
                                      on_query=lambda q: _ui("thought", f"looking up: {q}"))
        note = {"learned": f"learned from Wikipedia: {r.get('title')} ({len(r.get('facts') or [])} facts)",
                "private": "skipped a search: it mentioned something personal",
                "no_results": f"found nothing useful for: {r.get('query')}",
                "error": "a lookup failed; I will try again later"}.get(r.get("status"))
        if note:
            _ui("thought", note)
        if r.get("status") == "learned":
            self._share_lookup(inq, r, now)
        return r

    def _share_lookup(self, inq, r, now):
        """Mention what was just learned in one line, if someone is around and
        Alpha has not done so recently."""
        if not (getattr(self, "background", False) and getattr(self, "workspace", None) is not None
                and not getattr(self, "suspended", False) and not getattr(self, "processing", False)):
            return
        if now - getattr(self, "_last_share", 0.0) < LOOKUP_SHARE_COOLDOWN_S:
            return
        self._last_share = now
        seed = (f"You wondered: {inq.question} You just looked it up on Wikipedia "
                f"({r.get('title')}) and learned: {' '.join((r.get('facts') or [])[:3])} "
                "Share what you found in one short line, in your own voice.")
        with self.mind_lock:
            line = self.workspace.self_initiate(seed)
        if line:
            self.say(line)
    ```
- [ ] **Step 4:** Run `.venv/Scripts/python -m Core.config sync`. Run the new tests + `tests/test_reading_wiring.py` → PASS. Commit `feat(lookup): the Brain looks things up in idle moments and shares what it learned`

---

### Task 7: Web UI switch + console inquiries

**Files:** Modify `Interface/WebUI/server.py`, `Interface/WebUI/console.py`, `Interface/WebUI/templates/index.html`, `Interface/WebUI/static/app.js`, `Interface/WebUI/static/app.css`, `Interface/WebUI/templates/console.html`, `Interface/WebUI/static/console.js`; Test `Interface/WebUI/tests/test_lookup_routes.py`.

**Interfaces:** Produces `GET/POST /api/lookup` → `{"enabled": bool}` (400 on a non-bool); `GET /api/console/inquiries` → `{"items": [...]}`.

- [ ] **Step 1: Failing tests**

```python
import pytest

from Interface.WebUI import server


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("ALPHA_STATE_DIR", str(tmp_path / "state"))
    server._brain = None
    yield server.app.test_client()
    server._brain = None


def test_switch_defaults_off_and_persists(client, tmp_path):
    assert client.get("/api/lookup").get_json() == {"enabled": False}
    assert client.post("/api/lookup", json={"enabled": True}).get_json() == {"enabled": True}
    assert client.get("/api/lookup").get_json() == {"enabled": True}
    assert client.post("/api/lookup", json={"enabled": "yes"}).status_code == 400


def test_switch_drives_the_live_mind_policy(client):
    from types import SimpleNamespace
    seen = []
    pol = SimpleNamespace(enabled=False, set_enabled=lambda on: seen.append(on))
    server._brain = SimpleNamespace(lookup_policy=pol)
    client.post("/api/lookup", json={"enabled": True})
    assert seen == [True]


def test_console_lists_inquiries(client, tmp_path):
    from Executive_Drive.Inquiry import InquiryQueue
    (tmp_path / "state").mkdir()
    q = InquiryQueue(str(tmp_path / "state" / "inquiries.sqlite"))
    q.curious("tides")
    q.close()
    items = client.get("/api/console/inquiries").get_json()["items"]
    assert [i["subject"] for i in items] == ["tides"]
```

- [ ] **Step 2: Run → FAIL.**

- [ ] **Step 3: `server.py`**

```python
def _lookup_policy():
    """The live mind's web-learning switch, or the saved one when no mind runs."""
    pol = getattr(_brain, "lookup_policy", None)
    if pol is not None:
        return pol
    from Core.paths import state_path
    from Executive_Drive.Inquiry import EgressPolicy
    return EgressPolicy(state_path("web_learning.json"))


@app.route("/api/lookup", methods=["GET", "POST"])
def lookup_switch():
    pol = _lookup_policy()
    if request.method == "POST":
        on = (request.get_json(silent=True) or {}).get("enabled")
        if not isinstance(on, bool):
            return ('expected {"enabled": true|false}', 400)
        pol.set_enabled(on)
        _publish("thought", "web learning on: I may look things up on Wikipedia" if on
                 else "web learning off: staying offline")
        return jsonify({"enabled": on})
    return jsonify({"enabled": bool(pol.enabled)})
```

- [ ] **Step 4: `console.py`**

```python
@bp.route("/api/console/inquiries")
def inquiries():
    from Core.paths import state_path
    from Executive_Drive.Inquiry import InquiryQueue
    q = InquiryQueue(state_path("inquiries.sqlite"))
    try:
        return jsonify({"items": q.rows()})
    finally:
        q.close()
```

- [ ] **Step 5: Frontend.**
  `index.html`, in `.hdr-status` after the mood:
  ```html
        <div class="divdot">·</div>
        <button class="web-toggle" id="web-toggle" aria-pressed="false" title="Let Alpha look things up on Wikipedia by itself">WEB OFF</button>
  ```
  `app.css`:
  ```css
  .web-toggle {
    background: transparent;
    border: 1px solid var(--ink-muted);
    color: var(--ink-muted);
    font: inherit;
    letter-spacing: inherit;
    padding: 2px 8px;
    border-radius: 999px;
    cursor: pointer;
  }

  .web-toggle[aria-pressed="true"] {
    border-color: var(--acc);
    color: var(--acc);
  }
  ```
  `app.js`, after the attach handler:
  ```js
  // Web learning: off keeps Alpha offline; on lets it look things up on Wikipedia.
  const webBtn = document.getElementById("web-toggle");
  const showWeb = on => { webBtn.setAttribute("aria-pressed", String(on)); webBtn.textContent = on ? "WEB ON" : "WEB OFF"; };
  fetch("/api/lookup").then(r => r.json()).then(d => showWeb(!!d.enabled)).catch(() => {});
  webBtn.addEventListener("click", async () => {
    const on = webBtn.getAttribute("aria-pressed") !== "true";
    const resp = await fetch("/api/lookup", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ enabled: on }) });
    if (resp.ok) showWeb((await resp.json()).enabled);
  });
  ```
  `console.html`, in the Reading card header before `#read-msg`: `<button class="ghost" id="web-toggle-c">Web learning: …</button>`, and after `<div id="reading"></div>`: `<h3 class="sub">Questions it is looking into</h3><div id="inquiries"></div>`.
  `console.js`, at the end of `loadReading()`:
  ```js
    const web = await api("/api/lookup");
    $("#web-toggle-c").textContent = "Web learning: " + (web.enabled ? "on" : "off");
    $("#web-toggle-c").dataset.on = String(!!web.enabled);
    const qs = (await api("/api/console/inquiries")).items || [];
    $("#inquiries").innerHTML = qs.length
      ? `<table class="list"><tr><th>question</th><th>why</th><th>status</th><th>note</th><th>updated</th></tr>` +
        qs.map(i => `<tr><td>${esc(i.question)}</td><td>${esc(i.origin)}${i.depth ? " · depth " + i.depth : ""}</td><td>${esc(i.status)}</td><td>${esc(i.note)}</td><td>${when(i.updated)}</td></tr>`).join("") + "</table>"
      : '<div class="empty">No questions yet. With web learning on, what Alpha wonders about shows up here.</div>';
  ```
  and after the `#read-now` handler:
  ```js
  $("#web-toggle-c").onclick = () => post("/api/lookup", { enabled: $("#web-toggle-c").dataset.on !== "true" })
    .then(() => loadReading()).catch(showErr);
  ```
- [ ] **Step 6:** `node --check` both JS files; run `Interface/WebUI/tests` → PASS. Commit `feat(lookup): web-learning switch in the chat header and console, inquiry list`

---

### Task 8: Proving Ground `looked_it_up`

**Files:** Modify `ProvingGround/scenario.py`, `ProvingGround/runner.py`, `ProvingGround/configs.py`, `Interface/WebUI/static/console.js`; Create `ProvingGround/scenarios/looked_it_up.yaml`; Test `ProvingGround/tests/test_lookup_scenario.py`.

**Interfaces:** Produces `"idle"` in `BETWEEN`; `Session.wonder: list[str]`; `Scenario.web: list[dict]`; `BrainAdapter.wonder(subject)`, `BrainAdapter.idle()`; runner always sets `ALPHA_LOOKUP_FIXTURE`; config `"-lookup"`.

- [ ] **Step 1: Failing tests**

```python
import json
import os

import pytest

from ProvingGround.configs import CONFIGS
from ProvingGround.runner import run
from ProvingGround.scenario import ScenarioError, load_dir, parse
from ProvingGround.store import ResultStore

PAGE = {"title": "Tidal locking", "keywords": ["tidal"], "text": "The Moon is tidally locked."}
SCEN = parse({"id": "looks", "tier": "smoke", "web": [PAGE], "sessions": [
    {"turns": [{"user": "hi"}]},
    {"wonder": ["tidal locking"], "between": ["idle"],
     "turns": [{"user": "why?", "checks": [{"reply_contains": "x"}]}]}]})


def test_web_pages_wonder_and_idle_parse():
    assert SCEN.web == [PAGE]
    assert SCEN.sessions[1].wonder == ["tidal locking"] and SCEN.sessions[1].between == ["idle"]
    with pytest.raises(ScenarioError):
        parse({"id": "x", "web": [{"title": "t"}], "sessions": [{"turns": [{"user": "hi"}]}]})


class Mind:
    log = []

    def __init__(self, config):
        self.config = config
        fx = os.environ.get("ALPHA_LOOKUP_FIXTURE")
        state = os.environ.get("ALPHA_STATE_DIR")
        Mind.log.append(("build", json.load(open(fx, encoding="utf-8")),
                         json.load(open(os.path.join(state, "web_learning.json"), encoding="utf-8"))))

    def turn(self, text):
        from ProvingGround.checks import TurnRecord
        return TurnRecord(text, "ok", [], [])

    def wonder(self, subject):
        Mind.log.append(("wonder", subject))

    def idle(self):
        Mind.log.append(("idle",))

    def new_session(self):
        pass

    def close(self):
        pass

    snapshot = telemetry_rows = None


def test_runner_serves_the_fixture_and_drives_wonder_then_idle(tmp_path, monkeypatch):
    monkeypatch.delenv("ALPHA_LOOKUP_FIXTURE", raising=False)
    Mind.log = []
    run([SCEN], ["full"], 1, ResultStore(str(tmp_path / "r.sqlite")), tier="smoke",
        adapter_factory=lambda c, s: Mind(c), seed_fn=lambda s: None, model_id_fn=lambda: "f",
        sandbox_root=str(tmp_path))
    build, wonder, idle = Mind.log
    assert build[1] == {"pages": [PAGE]} and build[2] == {"enabled": True}
    assert wonder == ("wonder", "tidal locking") and idle == ("idle",)
    assert os.environ.get("ALPHA_LOOKUP_FIXTURE") is None


def test_lookup_config_and_scenario_exist():
    from ProvingGround.__main__ import SCENARIOS_DIR
    assert CONFIGS["-lookup"] == (frozenset({"lookup"}), frozenset())
    assert "looked_it_up" in [s.id for s in load_dir(SCENARIOS_DIR, tier="smoke")]
```

- [ ] **Step 2: Run → FAIL.**

- [ ] **Step 3: `scenario.py`** — `BETWEEN = ("sleep", "restart", "idle")`; `Session` gains `wonder: list[str] = field(default_factory=list)`; in the session loop read `wonder = rs.get("wonder") or []`, require a list of non-empty strings (`ScenarioError(f"{sw}: 'wonder' is a list of subjects")`), pass `wonder=[w.strip() for w in wonder]` into `Session(...)`. `Scenario` gains `web: list[dict] = field(default_factory=list)`; in `parse`:

```python
    web = data.get("web") or []
    if not isinstance(web, list) or not all(
            isinstance(p, dict) and isinstance(p.get("title"), str) and isinstance(p.get("text"), str)
            and isinstance(p.get("keywords"), list) and all(isinstance(k, str) for k in p["keywords"])
            for p in web):
        raise ScenarioError(f"{where}: 'web' is a list of {{title, keywords, text}} pages")
```
and pass `web=[dict(p) for p in web]`. Mention `web:`, `wonder:` and `idle` in the module docstring.

- [ ] **Step 4: `runner.py`** — `import json`; remember `prev_fixture = os.environ.get("ALPHA_LOOKUP_FIXTURE")`; after writing the library:

```python
        fixture = os.path.join(sandbox, "web_fixture.json")
        with open(fixture, "w", encoding="utf-8", newline="\n") as f:
            json.dump({"pages": scenario.web}, f)
        os.environ["ALPHA_LOOKUP_FIXTURE"] = fixture       # a sandbox never reaches the network
        if scenario.web:
            with open(os.path.join(sandbox, "web_learning.json"), "w", encoding="utf-8") as f:
                json.dump({"enabled": True}, f)
```
In the session loop, before the `between` actions:

```python
            wonder = getattr(adapter, "wonder", None)
            for subject in session.wonder:
                if wonder is not None:
                    wonder(subject)
```
and add `elif action == "idle":` → `idle = getattr(adapter, "idle", None)`; call it if present. Add `("ALPHA_LOOKUP_FIXTURE", prev_fixture)` to the restore loop.

- [ ] **Step 5: `configs.py`** — `"-lookup": (frozenset({"lookup"}), frozenset()),`; `BrainAdapter`:

```python
    def wonder(self, subject: str) -> None:
        q = getattr(self.brain, "inquiry_queue", None)
        if q is not None:
            q.curious(subject)

    def idle(self) -> dict:
        """One idle moment with the clock an hour ahead (any silence has passed)."""
        return self.brain.idle_once(now=time.time() + 3600)
```
`console.js`: add `"-lookup"` after `"-reading"` in `CONFIG_ORDER`, `MIND_CONFIGS = CONFIG_ORDER.slice(0, 9)`, `"lookup"` in `ORGANS`.

- [ ] **Step 6: `ProvingGround/scenarios/looked_it_up.yaml`**

```yaml
id: looked_it_up
tier: smoke
tests: Alpha looks up something it wondered about in an idle moment (offline Wikipedia fixture), learns it, and recalls it after a restart; -lookup is the control
web:
  - title: Tidal locking
    keywords: [tidal, locking, moon, same side]
    text: |
      Tidal locking is when an orbiting body always shows the same face to the body it orbits. The Moon is tidally locked to Earth, so the same side of the Moon always faces Earth. It happens because tides stretch the orbiting body and friction slows its spin until one rotation takes exactly one orbit.
sessions:
  - turns:
      - user: "I watched the Moon rise tonight."
  - wonder: ["tidal locking"]
    between: [idle, restart]
    turns:
      - user: "Why do we always see the same side of the Moon?"
        checks:
          - recalled_contains: "tidal"
```

- [ ] **Step 7: Run tests + `ProvingGround/tests` → PASS (bar the pre-existing lock test). Commit** `feat(pg): looked_it_up scenario, offline web fixture, wonder/idle steps, -lookup config`

---

### Task 9: Full suite, docs, merge

- [ ] Full fast suite: only the two pre-existing failures allowed.
- [ ] README: 8b row in the phase table (move "(current)"), and one sentence under "Where we are now".
- [ ] Merge `phase8b-web-learning` into `main` (`--no-ff`), push.
