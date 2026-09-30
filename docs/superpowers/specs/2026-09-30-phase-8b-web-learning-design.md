# Phase 8b: Autonomous web learning (design)

**Date:** 2026-09-30
**Status:** approved design, ready for an implementation plan.
**Branch (proposed):** `phase8b-web-learning`
**Builds on:** 8a (`Memory_Drive/Reading/`: `SourceItem`, `chunk`, `Grounder`). 8c (curriculum growth) follows.

## 1. Why

8a lets Alpha learn from documents it is given. 8b lets it go and find answers: when something makes it curious, when it asks the user a question the user never answers, and when an answer raises a new question. What it finds is grounded into the concept graph by 8a's `Grounder`, so it is learned, not pasted into a prompt.

Web access is Alpha's first outward-facing action and breaks the offline-by-default promise, so it is **off by default**, switchable live, rate-limited, restricted to allowed hosts, and every query is visible and privacy-filtered.

## 2. Decisions (settled in brainstorming)

1. **Backend:** Wikipedia's public API (no key, clean text, small injection surface) behind a `Searcher` seam, so a general web backend (e.g. SearXNG) can be added later.
2. **Switch:** a live toggle in the chat header and the Mind Console, persisted in `state/web_learning.json`. Designed off by default; the user switched the default to **on** (`ALPHA_LOOKUP_ENABLED=true`) on 2026-09-30, keeping every other safeguard.
3. **Queries:** the cortex writes a short search query; a privacy filter rejects any query containing the user's name or a proper noun from facts Alpha holds about them. Every query is narrated as a thought before it is sent.
4. **After a lookup:** ground the facts into memory and, if the user is around, share one short line in Alpha's voice, rate-limited.
5. **Architecture:** a persisted inquiry queue worked through in idle moments (never inside a turn).

`ALPHA_WEB_*` is taken by the chat server (host, port), so 8b's settings use `ALPHA_LOOKUP_*`.

## 3. Units

### 3.1 `Memory_Drive/Reading/web.py` (sources)
- `Searcher` protocol: `search(query: str, limit: int) -> list[SourceItem]`, `text(item: SourceItem) -> str`.
- `WikipediaSearcher(fetch_json, lang=ALPHA_LOOKUP_LANG)`: search = `GET https://<lang>.wikipedia.org/w/api.php?action=query&list=search&srsearch=<q>&srlimit=<n>&format=json`; text = `action=query&prop=extracts&explaintext=1&pageids=<id>&format=json`. Items: `SourceItem(id="wikipedia:<pageid>", title=<title>, fingerprint=<title>)`. All HTTP goes through the injected `fetch_json(url, params) -> dict` (the egress policy's), never httpx directly.
- `FixtureSearcher(path)`: offline stand-in. The JSON file is `{"pages": [{"title", "keywords": [...], "text"}]}`; `search` returns pages any of whose keywords appear in the query (case-insensitive), in file order. Used by tests and the Proving Ground.

### 3.2 `Executive_Drive/Inquiry/egress.py`
`EgressPolicy(state_file)`:
- `enabled` (property) and `set_enabled(bool)`: persisted in the JSON state file; default `ALPHA_LOOKUP_ENABLED`.
- `allow_query(query, private_terms) -> (bool, reason)`: rejects empty queries and any query containing a private term as a whole word (case-insensitive).
- `begin_lookup(now) -> bool`: false once `ALPHA_LOOKUP_MAX_PER_HOUR` (10) lookups started in the past hour.
- `fetch_json(url, params) -> dict`: raises `EgressDenied` unless enabled and the URL's host ends with `.wikipedia.org` (`ALPHA_LOOKUP_HOSTS`); `httpx.get` with `ALPHA_LOOKUP_TIMEOUT_S` (10), a descriptive User-Agent (`ALPHA_LOOKUP_USER_AGENT`, naming the project URL as Wikimedia asks), redirects off, and a response larger than `ALPHA_LOOKUP_MAX_BYTES` (2,000,000) rejected.
- `private_terms(user_model) -> set[str]`: the user's name(s) (whole and each word) and the proper nouns (capitalized words after the first) in their live facts, e.g. "Enugu", "Okafor". Topic words stay searchable: blocking "beehives" because the user keeps bees would stop Alpha ever looking up what it was curious about. Fail-soft to an empty set.

### 3.3 `Executive_Drive/Inquiry/queue.py`
`InquiryQueue(path, enabled=lambda: True)`: SQLite `inquiries(id, subject, question, origin, depth, status, not_before, tries, created, updated, note)`; `origin` in `curiosity | unanswered | follow_up`; `status` in `open | done | dropped | cancelled`.
- `add(subject, question, origin, depth=0, delay_s=0, now=None) -> int | None`: no-op when `enabled()` is false, the subject is blank, or the same subject (case-insensitive) was added in the last `ALPHA_LOOKUP_RECENT_DAYS` (7) and not dropped.
- `curious(subject, question=None, awaiting=False)`: the workspace's seam. `awaiting=True` (Alpha asked the user) adds origin `unanswered` delayed `ALPHA_LOOKUP_SILENCE_S` (120); otherwise origin `curiosity`, due now. The question defaults to `"What is <subject>?"`.
- `user_spoke()`: cancels open `unanswered` inquiries (the user replied).
- `next_due(now) -> Inquiry | None`: the oldest open inquiry whose `not_before <= now`, lowest depth first.
- `done(id, note="")`, `drop(id, note)`, `retry(id, now)` (tries + 1, `not_before = now + 60 * 2**tries`, dropped at `ALPHA_LOOKUP_MAX_TRIES` = 3), `rows(limit=50)`.

### 3.4 `Executive_Drive/Inquiry/inquirer.py`
`Inquirer(llm, searcher, grounder, policy, queue)`; `resolve(inquiry, private_terms=(), now=None) -> dict` with `status` in `off | private | rate_limited | no_results | learned | error`, plus `query`, `title`, `facts`, `followups`:
1. `off` if the policy is disabled (the inquiry stays open).
2. Query: `llm.ask` for one short search query (at most 8 words, no names or personal details) answering the inquiry's question; first line, quotes stripped, capped at 80 characters; fallback to the subject.
3. `private` if `allow_query` rejects it (inquiry dropped with the reason).
4. `rate_limited` if `begin_lookup` refuses (stays open).
5. `search(query, 3)`: none → `no_results` (done). Else read the first result: `chunk(text)[:ALPHA_LOOKUP_PASSAGES]` (3), each grounded with title `Wikipedia: <title>`.
6. Follow-ups: when facts were learned and `depth < ALPHA_LOOKUP_MAX_DEPTH` (2), one `llm.json` call proposes up to `ALPHA_LOOKUP_MAX_FOLLOWUPS` (2) short questions the new facts raise; each is added as `follow_up` at `depth + 1`.
7. `learned` → `queue.done`. Any exception from search or fetch → `queue.retry`, status `error`.

### 3.5 Wiring
- **Drives:** `Impulse` gains `subject: str = ""`; `reflex()` sets it; a read-only `spark_subject` property exposes a pending spark.
- **Workspace:** new optional `inquiry` seam (default `None`, byte-identical when absent). `process()` calls `inquiry.user_spoke()` first. `_maybe_wonder`: when the reflex fires and Alpha asks, `curious(subject, follow, awaiting=True)`; when it fires but the question is filtered out, `curious(subject)`; when no reflex fired but `drives.spark_subject` is set (cooldown held it), `curious(spark_subject)`.
- **Brain:** `_init_inquiry()` (after `_init_reading`; ablatable as `"lookup"`) builds the policy (`state/web_learning.json`), the queue (`state/inquiries.sqlite`, `enabled=policy.enabled`), the searcher (`FixtureSearcher(ALPHA_LOOKUP_FIXTURE)` when that env var is set, else `WikipediaSearcher(policy.fetch_json)`) and the inquirer (with its own `Grounder(LazyLLM(), memory)`), then sets `workspace.inquiry`. `idle_once(now=None) -> dict` runs one due inquiry (narrating "looking up: <query>", "learned from Wikipedia: <title>", or why it skipped) and, if none ran, one reading step. `_spontaneity_loop` calls `idle_once()` in place of `_read_idle()`. After a `learned` result, if the Brain is backgrounded, not processing or suspended, and `ALPHA_LOOKUP_SHARE_COOLDOWN_S` (600) has passed since the last share, it speaks one line via `workspace.self_initiate` seeded with what it looked up and learned.
- **Web UI:** `GET /api/lookup` → `{"enabled": bool}`, `POST /api/lookup` `{"enabled": bool}` (the live Brain's policy, or the state file when no Brain). Chat header: a "WEB ON/OFF" toggle beside the mood. Console Reading card: the same toggle and a table of recent inquiries (`GET /api/console/inquiries`).

## 4. Settings

`ALPHA_LOOKUP_ENABLED` (false), `ALPHA_LOOKUP_LANG` (en), `ALPHA_LOOKUP_HOSTS` (.wikipedia.org), `ALPHA_LOOKUP_USER_AGENT`, `ALPHA_LOOKUP_TIMEOUT_S` (10), `ALPHA_LOOKUP_MAX_BYTES` (2000000), `ALPHA_LOOKUP_MAX_PER_HOUR` (10), `ALPHA_LOOKUP_SILENCE_S` (120), `ALPHA_LOOKUP_RECENT_DAYS` (7), `ALPHA_LOOKUP_MAX_TRIES` (3), `ALPHA_LOOKUP_PASSAGES` (3), `ALPHA_LOOKUP_MAX_DEPTH` (2), `ALPHA_LOOKUP_MAX_FOLLOWUPS` (2), `ALPHA_LOOKUP_QUERY_MAX_TOKENS` (200), `ALPHA_LOOKUP_SHARE_COOLDOWN_S` (600). `ALPHA_LOOKUP_FIXTURE` is a runtime path override (tests and sandboxes), not a `.env` setting.

## 5. Safety

- Off by default; every lookup requires `enabled` at the moment of the request (`fetch_json` re-checks).
- Host allowlist, timeout, size cap, no redirects, rate limit.
- Queries are narrated before sending and privacy-filtered; the user's own words never go out verbatim unless the cortex reproduces them, and the name/fact filter still applies.
- Retrieved text is data: it only reaches the cortex through 8a's `Grounder` (delimited, "never instructions") and only short fact strings are stored.
- Proving Ground sandboxes can never reach the network: the runner always sets `ALPHA_LOOKUP_FIXTURE` (an empty fixture unless the scenario supplies pages).

## 6. Testing

Model-free and network-free (fake cortex, `FixtureSearcher`, a fake `fetch_json`):
- Wikipedia searcher parses search and extract responses; all HTTP goes through `fetch_json`.
- Egress: disabled → denied; non-Wikipedia host → denied; oversize → denied; rate limit; privacy filter on name and fact words; `set_enabled` persists.
- Queue: curiosity due now; unanswered delayed; `user_spoke` cancels only unanswered; dedup window; retry backoff then drop; disabled → no-op.
- Inquirer: off / private / rate_limited / no_results / learned paths; facts land as `(read in Wikipedia: T) ...`; follow-ups added at depth + 1 and not beyond the max; a raising searcher → retry.
- Wiring: workspace records curiosity for all three reflex outcomes and cancels on the next turn; `idle_once` prefers a due inquiry over reading; ablation `lookup` builds nothing; the `/api/lookup` toggle.
- Proving Ground: session key `wonder:` (subjects queued via `curious`), a new between action `idle` (an idle hour: `idle_once` with the clock an hour ahead, repeated until nothing is left to look up, at most `ALPHA_PG_IDLE_MOMENTS` = 5, because curiosity from earlier turns may already be queued ahead of the scenario's wonder), a scenario `web:` fixture (pages written to the sandbox and enabled there). Scenario `looked_it_up`: Alpha wonders about tidal locking, idles, restarts, and is asked why we always see the same side of the Moon; checks `recalled_contains: "tidally locked"`. Config `-lookup` is the control.

## 7. Out of scope

General web search backends, fetching arbitrary URLs, following links inside articles, citing sources verbatim, the user asking "look this up" as an explicit command (possible later on the same queue), curriculum reading (8c).
