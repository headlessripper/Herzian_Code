# Phase 15-A: where each memory came from (design)

**Date:** 2026-10-03
**Status:** approved design (Part 1 and Part 2).
**Branch:** `phase15a-provenance`
**Builds on:** Phase 14 (recall by match + association, lived-first ranking). First of Phase 15: A provenance → B long-run benchmark → C people → D consolidation → E goals and decisions.

## 1. Why

A memory's source lived only in a text prefix ("(read in Book)", "(read in Wikipedia: X)", "A daydream of mine: "); generalised facts and conversation gists had no mark; nothing recorded who a memory was with or which conversation it came from. Source memory (knowing where you learned something) is what lets a mind keep its musings apart from facts about you, say "last time you told me...", and later tell people apart (15-C) and consolidate (15-D).

## 2. What is stored

New columns on `observations` (additive, idempotent migration, as the emotion columns were):

| column | values |
|---|---|
| `source` | `lived` (conversation) · `read` (library) · `web` (a lookup) · `dream` (a daydream) · `general` (a fact distilled in sleep) · `self` (Alpha's own diary) |
| `origin` | the book title or the article (title or URL); empty for lived |
| `person` | who it was with: `"user"` until 15-C; empty for anything not lived |
| `session` | conversation id; a new session starts after `ALPHA_SESSION_GAP_S` (1800 s) without a turn |

Writers pass them explicitly: `GraphMemory.remember(text, ..., source="lived", origin="", person="", session="")`. `EpisodicMemory.encode` writes lived with person and session (the workspace keeps the session id); the grounder writes `read` with the book as origin, or `web` (a title starting "Wikipedia: ") with the article; the wanderer writes `dream` without the prefix; sleep's generalising writes `general`.

**Migration of existing rows** (once, when `source` is missing): "(read in Wikipedia: X) fact" → web, origin X; "(read in T) fact" → read, origin T; "A daydream of mine: t" → dream; anything else → lived, person "user", sessions rebuilt from `created` gaps. The prefix is stripped from the stored text and its embedding recomputed when an embedder is available (`GraphMemory` runs it, since storage has none).

All prefix tests move to the column: `is_read`/`is_lived` become lookups by source, the read cap and read weight use it, the autobiography and generalising read `source == "lived"`, `recent(lived_only=True)` filters by column, and `tools/clean_memory.py` reads the column.

## 3. How it is used

**In the prompt.** Recall keeps returning strings. The workspace looks up provenance for what it recalled (`storage.meta_for(texts)`) and renders each memory with its source and when:

- `(you told me, 3 days ago) ...` (lived), `(read in Physics 10-12, last week) ...`, `(looked up: Happiness, yesterday) ...`, `(my daydream, today) ...`, `(I worked out, 2 days ago) ...` (general), `(from my diary, ...)` (self).

`relative_time(ts, now)`: just now (< 10 min), earlier today, yesterday, N days ago (< 7), last week (< 14 days), N weeks ago (< 60 days), N months ago. The memory header (`workspace/memory_header`) explains the labels.

**"Last time".** A turn about the past (cues: "last time", "before", "yesterday", "earlier", "remember when", "what did we talk about", "previous", "last week") also brings in the gists of the most recent *previous* session (`ALPHA_SESSION_RECALL_K` = 3), labelled `(last conversation, 2 days ago)`.

**Episodes.** `Episode` gains `source`, `person`, `session`; recall fills them.

**Console.** Each sleep records memory counts by source (`memory.by_source`); the Brain tab's memory chart shows lived / read / web / dream / general.

## 4. Settings

`ALPHA_SESSION_GAP_S` (1800), `ALPHA_SESSION_RECALL_K` (3).

## 5. Testing

- Migration: each prefix kind parsed and stripped; lived rows get person "user" and sessions split at gaps; running it twice changes nothing.
- Writers: encode → lived with person and session; grounder → read / web with origin; wanderer → dream; generalise → general.
- Ranking, the read cap, `recent(lived_only)` use the column, not text.
- `relative_time` labels at each boundary.
- A "last time" turn brings the previous session's gists, not the current session's; an ordinary turn does not.
- The rendered memory block carries source and when; a memory without provenance (old fakes) renders bare.
- Full suite passes.

## 6. Out of scope

Telling people apart (15-C; `person` stays "user"), consolidation (15-D), the long-run benchmark (15-B).
