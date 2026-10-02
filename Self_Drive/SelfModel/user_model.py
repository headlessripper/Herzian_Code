"""UserModel Alpha's theory of mind: a fallible, fading sense of the person it talks to.

Phase 2 kept a durable record of the user's self-disclosures (name, preferences, where
they live, ...), captured heuristically from the same kind of cues the salience gate
watches for. It is read into every reply so Alpha relates to a specific person, and
updated each turn. Its own concern (facts ABOUT the user) is distinct from the salience
gate (is-this-worth-remembering-at-all), so it keeps its own cue list.

Hardening (2026-09-02): a *persistent* model that never forgot and asserted every fact as
truth let a stranger's one-off test disclosure ("Hi my name is Samuel...") brand every
later user, which a weak model then recited verbatim. So facts are now structured records
that carry recency and a mention count; a new name supersedes an old one; stale facts age
out; a name seen once is held tentatively; and summary() frames the whole thing as a loose
impression the mind must not recite not an authoritative dossier. Everything is fail-soft.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from Core import clock

log = logging.getLogger("alpha.cognition")

# How long an un-refreshed fact stays in mind before it ages out. Generous: a real,
# ongoing relationship keeps refreshing what matters, while ancient one-off test data
# eventually falls away instead of persisting forever.
from Core.config import setting
from Core.system_msg import msg

_DEFAULT_TTL_SECONDS = setting("ALPHA_USER_FACT_TTL_S", 2592000,
                               "Seconds a fact about the user stays live (30 days); 0 = forever.")
MAX_FACTS = setting("ALPHA_USER_MAX_FACTS", 50, "Facts about the user kept.")
SUMMARY_FACTS = setting("ALPHA_USER_SUMMARY_FACTS", 12, "Facts about the user shown to the cortex per turn.")

# A name is the highest-stakes fact (it's the thing a weak model recites as "you are X"),
# so a single self-disclosure is not enough to assert it. A just-heard name is held
# quietly until it's been confirmed this many times, then it may surface. This is what
# stops a stranger's one-off test ("Hi my name is Samuel...") from branding every user.
_NAME_CONFIRM_THRESHOLD = setting("ALPHA_USER_NAME_CONFIRMATIONS", 2,
                                  "Times a name must be heard before Alpha uses it.")

# Name self-disclosure cues. Kept separate because a name is singular (the newest
# supersedes the old) and higher-stakes (it's the thing that gets recited).
_NAME_CUES = ("my name is", "my first name is", "i am called", "i'm called", "call me")
_SURNAME_CUES = ("my surname is", "my last name is", "my family name is")

# The same disclosures as the appraisal phrases them ("first name is X",
# "the user's surname is X"): kept as a name, not a loose fact (Phase 14).
_WHOSE = r"^(?:the user'?s |user'?s |their |his |her |my )?"
_FACT_SURNAME = re.compile(_WHOSE + r"(?:sur|last |family )name is ([\w'-]+)", re.IGNORECASE)
_FACT_NAME = re.compile(_WHOSE + r"(?:first |given )?name is ([\w'-]+(?: [A-Z][\w'-]*)?)", re.IGNORECASE)


def _fact_kind(fact: str):
    """('surname'|'name', value) if an appraised fact states a name, else None."""
    f = (fact or "").strip().rstrip(".")
    m = _FACT_SURNAME.match(f)
    if m:
        return ("surname", m.group(1))
    m = _FACT_NAME.match(f)
    if m:
        return ("name", m.group(1))
    return None

# Other durable self-disclosures. Matched anywhere in the utterance.
_FACT_CUES = (
    "i like", "i love", "i prefer", "i hate", "i enjoy",
    "i live", "i work", "my favorite", "my favourite",
    "remember that i",
)


def _extract(text: str):
    """Return (kind, value) for a self-disclosure, or None. kind is 'name' or 'fact'.

    For names, pull out just the name (the run of name-like tokens after the cue), not
    the whole rambling line. For facts, keep the salient clause, trimmed and length-capped.
    """
    low = text.lower()

    for cue in _SURNAME_CUES:
        i = low.find(cue)
        if i != -1:
            tok = text[i + len(cue):].strip(" '\"").split()
            clean = tok[0].strip(",.!?;:'\"") if tok else ""
            if clean:
                return ("surname", clean)

    for cue in _NAME_CUES:
        i = low.find(cue)
        if i == -1:
            continue
        after = text[i + len(cue):].strip(" '\"")
        tokens: list[str] = []
        for tok in after.split():
            clean = tok.strip(",.!?;:'\"")
            if not clean:
                break
            # Stop at the first lowercase word once we already have a name token,
            # so "Samuel, nice to meet you" -> "Samuel" and "Mary Anne" stays whole.
            if tokens and not clean[:1].isupper():
                break
            tokens.append(clean)
            if len(tokens) >= 3:
                break
        name = " ".join(tokens).strip()
        if name:
            return ("name", name)

    if any(cue in low for cue in _FACT_CUES):
        clause = re.split(r"[.!?]", text, maxsplit=1)[0].strip().rstrip(",;: ")
        words = clause.split()
        if len(words) > 14:
            clause = " ".join(words[:14])
        if clause:
            return ("fact", clause)

    return None


# Phase 13: a fact the appraisal hands over is kept only if it is about the
# person: not spoken as the listener ("I", "my"), not about the listener
# ("assistant", "you") and not about the moment ("is asking", "tested").
_NOT_ABOUT_THEM = re.compile(
    r"\b(i|me|my|mine|myself|you|your|yours|yourself|assistant|alpha|the ai|chatbot)\b"
    r"|\b(is|was|are|were) (asking|wondering|testing|checking|surprised|curious)\b"
    r"|\b(asked|tested|wants? to know|wanted to know)\b",
    re.IGNORECASE)


def about_the_user(fact: str) -> bool:
    """True if `fact` is a durable fact about the person, not about the
    listener or about this moment of the conversation."""
    return bool((fact or "").strip()) and not _NOT_ABOUT_THEM.search(fact)


class UserModel:
    def __init__(self, path: str | None = None, max_facts: int = MAX_FACTS,
                 ttl_seconds: float = _DEFAULT_TTL_SECONDS):
        self.path = path
        self.max_facts = max_facts
        self.ttl_seconds = ttl_seconds
        # Each fact is a record: {"text": str, "kind": "name"|"fact", "ts": float, "count": int}.
        self._facts: list[dict] = []

    # ---- record helpers (all fail-soft over malformed entries) ----------------
    @staticmethod
    def _rec_text(rec) -> str:
        if isinstance(rec, dict):
            t = rec.get("text")
            return t if isinstance(t, str) else ""
        if isinstance(rec, str):
            return rec
        return ""

    @staticmethod
    def _rec_kind(rec) -> str:
        if isinstance(rec, dict) and rec.get("kind") in ("name", "surname", "fact"):
            return rec["kind"]
        # Old flat strings / unknown: infer from content.
        text = UserModel._rec_text(rec).lower()
        return "name" if any(c in text for c in _NAME_CUES) else "fact"

    def _add(self, kind: str, value: str, now: float | None = None) -> None:
        """Insert-or-reinforce one record (the shared core of both note() paths)."""
        value = (value or "").strip()
        if not value:
            return
        ts = clock.now() if now is None else now

        if kind in ("name", "surname"):
            # A name is singular: supersede any previous name. Bump count only if it's
            # the same name being confirmed again.
            existing = next((r for r in self._facts if isinstance(r, dict)
                             and r.get("kind") == kind), None)
            if existing is not None and (existing.get("text") or "").lower() == value.lower():
                existing["ts"] = ts
                existing["count"] = int(existing.get("count", 1)) + 1
            else:
                self._facts = [r for r in self._facts
                               if not (isinstance(r, dict) and r.get("kind") == kind)]
                self._facts.append({"text": value, "kind": kind, "ts": ts, "count": 1})
        else:
            existing = next((r for r in self._facts if isinstance(r, dict)
                             and r.get("kind") == "fact"
                             and (r.get("text") or "").lower() == value.lower()), None)
            if existing is not None:
                existing["ts"] = ts
                existing["count"] = int(existing.get("count", 1)) + 1
            else:
                self._facts.append({"text": value, "kind": "fact", "ts": ts, "count": 1})

        if len(self._facts) > self.max_facts:
            self._facts = self._facts[-self.max_facts:]

    def note(self, user_text: str, now: float | None = None, facts: list | None = None) -> None:
        """facts: what the appraisal judged salient (None without an appraiser).
        A stated name or surname is kept as one, whichever path heard it, and
        counted once per turn; the explicit phrase rules ("my name is ...")
        always run, so a turn is not lost when the cortex is down."""
        heard: set[tuple[str, str]] = set()
        changed = False

        def add(kind, value):
            nonlocal changed
            key = (kind, value.lower())
            if kind in ("name", "surname") and key in heard:
                return
            heard.add(key)
            self._add(kind, value, now)
            changed = True

        for f in facts or []:
            if isinstance(f, str) and f.strip():
                if not about_the_user(f):
                    log.info("not a fact about the user, not kept: %s", f.strip())
                    continue
                named = _fact_kind(f)
                add(*(named or ("fact", f.strip())))
        text = (user_text or "").strip()
        parsed = _extract(text) if text else None
        if parsed is not None and (parsed[0] != "fact" or not facts):
            add(*parsed)
        if changed:
            self.save()

    def _live_facts(self, now: float) -> list[dict]:
        """Structured records that haven't aged out, newest-relevant last. Fail-soft."""
        live: list[dict] = []
        for rec in self._facts:
            try:
                text = self._rec_text(rec).strip()
                if not text:
                    continue
                ts = rec.get("ts", 0.0) if isinstance(rec, dict) else 0.0
                try:
                    ts = float(ts)
                except (TypeError, ValueError):
                    ts = 0.0
                if self.ttl_seconds and now - ts > self.ttl_seconds:
                    continue  # stale aged out
                live.append({
                    "text": text,
                    "kind": self._rec_kind(rec),
                    "count": int(rec.get("count", 1)) if isinstance(rec, dict) else 1,
                    "ts": ts,
                })
            except Exception:
                continue  # never let one bad record break the summary
        return live

    def beliefs(self, now: float | None = None) -> list[str]:
        """The live facts about the user, plain (for the appraisal to check a turn against)."""
        said = {"name": "name is {}", "surname": "surname is {}"}
        return [said.get(r["kind"], "{}").format(r["text"])
                for r in self._live_facts(clock.now() if now is None else now)]

    def summary(self, now: float | None = None, uncertain: bool = False,
                changed_at: float | None = None) -> str:
        """uncertain: something seems to have changed (volatility is high), so the
        impression is framed as possibly out of date and a name is only used if
        it was heard again since the change (changed_at)."""
        now = clock.now() if now is None else now
        live = self._live_facts(now)
        if not live:
            return ""

        lines: list[str] = []
        surname = next((r["text"] for r in live if r["kind"] == "surname"), None)
        named = False
        for rec in live[-SUMMARY_FACTS:]:
            if rec["kind"] == "name":
                # A name is only surfaced once confirmed; a single, unconfirmed mention
                # is held quietly and never injected, so it can't be recited as identity.
                heard_since = not uncertain or changed_at is None or rec["ts"] >= changed_at
                if rec["count"] >= _NAME_CONFIRM_THRESHOLD and heard_since:
                    full = f"{rec['text']} {surname}" if surname else rec["text"]
                    lines.append(f"- their name is {full}")
                    named = True
            elif rec["kind"] == "surname":
                continue
            else:
                lines.append(f"- {rec['text']}")
        if surname and not named:
            lines.insert(0, f"- their surname is {surname}")
        if not lines:
            return ""

        header = msg("self/user_model_uncertain") if uncertain else msg("self/user_model_header")
        return header + "\n" + "\n".join(lines)

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"facts": self._facts, "updated": clock.now()}, f, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("user model save failed: %s", e)

    @classmethod
    def load(cls, path: str, max_facts: int = MAX_FACTS,
             ttl_seconds: float = _DEFAULT_TTL_SECONDS) -> "UserModel":
        um = cls(path=path, max_facts=max_facts, ttl_seconds=ttl_seconds)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
            raw = data.get("facts", [])
            migrated_ts = data.get("updated", 0.0)
            try:
                migrated_ts = float(migrated_ts)
            except (TypeError, ValueError):
                migrated_ts = 0.0
            facts: list[dict] = []
            for item in raw:
                if isinstance(item, dict) and isinstance(item.get("text"), str) and item["text"].strip():
                    kind = item.get("kind") if item.get("kind") in ("name", "surname", "fact") \
                        else um._rec_kind(item)
                    text = item["text"].strip()
                    named = _fact_kind(text) if kind == "fact" else None
                    if named is not None:          # "surname is Great" stored loose before Phase 14
                        kind, text = named
                    facts.append({
                        "text": text,
                        "kind": kind,
                        "ts": float(item.get("ts", migrated_ts) or migrated_ts),
                        "count": int(item.get("count", 1)),
                    })
                elif isinstance(item, str) and item.strip():
                    # Old flat-string format: re-extract cleanly so a rambling stored
                    # line ("Hi my name is Samuel, nice to meet...") becomes just the name.
                    parsed = _extract(item.strip())
                    if parsed is None:
                        facts.append({"text": item.strip(), "kind": um._rec_kind(item),
                                      "ts": migrated_ts, "count": 1})
                    else:
                        kind, value = parsed
                        facts.append({"text": value, "kind": kind, "ts": migrated_ts, "count": 1})
            um._facts = facts
        except (FileNotFoundError, json.JSONDecodeError):
            pass
        except Exception as e:
            log.error("user model load failed: %s", e)
        return um
