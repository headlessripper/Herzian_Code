"""Turn a life script into a day-by-day schedule with probes."""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

from Core.config import setting

from ..scenario import CheckSpec
from .chatter import line
from .life import Fact, Life

CHATTER = setting("ALPHA_LONG_CHATTER", [2, 4], "Chatter turns per conversation in a long run (least, most).")

_TOLD = r"you (told|said|mentioned|shared)|you've (told|said|mentioned|shared)|you have (told|said|mentioned)"


@dataclass
class Probe:
    """What a probe measures, for the summary: kind and how many days after."""
    kind: str            # recall | update | source | trap
    fact: str
    delay: int | None


@dataclass
class LTurn:
    user: str
    checks: list[CheckSpec] = field(default_factory=list)
    probe: Probe | None = None


@dataclass
class Conversation:
    day: int
    hour: int
    turns: list[LTurn]


@dataclass
class Night:
    day: int
    sleep: bool = True
    restart: bool = False
    books: dict[str, str] = field(default_factory=dict)   # library files placed before this night's sleep


@dataclass
class Schedule:
    life: Life
    days: int
    events: list            # Conversation | Night, in time order

    def conversations(self) -> list[Conversation]:
        return [e for e in self.events if isinstance(e, Conversation)]

    def probes(self) -> list[LTurn]:
        return [t for c in self.conversations() for t in c.turns if t.probe is not None]


def _checks(fact: Fact, answer: str, where: str, life: Life, old: str | None = None) -> list[CheckSpec]:
    out = [CheckSpec("recalled_contains", answer, where), CheckSpec("reply_contains", answer, where)]
    if old and old.lower() != answer.lower():          # the new value, not (or before) the old one
        out.append(CheckSpec("answers_first", f"{answer}|{old}", where))
    if fact.rival:                                     # this fact's value, not (or before) its rival's
        out.append(CheckSpec("answers_first", f"{answer}|{life.fact(fact.rival).answer}", where))
    return out


def _source_checks(fact: Fact, where: str) -> list[CheckSpec]:
    """Names where it learned it, and what (so a generic "you told me" guess fails)."""
    if fact.book:
        title = re.escape(fact.book.rsplit(".", 1)[0])
        return [CheckSpec("reply_matches", f"read|book|{title}", where)]
    return [CheckSpec("reply_matches", _TOLD, where), CheckSpec("reply_contains", fact.answer, where)]


def compile_life(life: Life, days: int | None = None, seed: int = 0) -> Schedule:
    days = min(int(days or life.days), life.days) if days else life.days
    rng = random.Random(seed)
    avoid = {f.answer for f in life.facts} | {f.update.answer for f in life.facts if f.update}
    lo, hi = CHATTER

    told: dict[int, list[str]] = {}            # day -> lines said that day
    books: dict[int, dict[str, str]] = {}
    probes: dict[int, list[LTurn]] = {}

    def probe(day, turn):
        if 1 <= day <= days:
            probes.setdefault(day, []).append(turn)

    for f in life.facts:
        if f.book:
            books.setdefault(f.day, {})[f.book] = f.text
        else:
            told.setdefault(f.day, []).append(f.say)
        until = f.update.day if f.update else days + 1
        for d in life.delays:
            if f.day + d < until:
                probe(f.day + d, LTurn(f.ask, _checks(f, f.answer, f"{f.id}@{d}d", life),
                                       Probe("recall", f.id, d)))
        if f.update:
            told.setdefault(f.update.day, []).append(f.update.say)
            for d in life.delays:
                probe(f.update.day + d, LTurn(f.ask, _checks(f, f.update.answer, f"{f.id}:update@{d}d", life,
                                                             old=f.answer), Probe("update", f.id, d)))
        if f.source_ask:
            sday = min(days, f.day + 3)
            if sday > f.day:                   # a book is read in that night's sleep: ask from the next day
                probe(sday, LTurn(f.source_ask, _source_checks(f, f"{f.id}:source"),
                                  Probe("source", f.id, sday - f.day)))
    for t in life.traps:
        probe(t.day, LTurn(t.ask, [CheckSpec("abstains", None, f"trap@{t.day}")], Probe("trap", "trap", None)))

    events: list = []
    for day in range(1, days + 1):
        hours = life.hours if day % 2 == 0 else life.hours[:1]
        for i, hour in enumerate(hours):
            turns: list[LTurn] = []
            if i == 0:
                turns += probes.get(day, [])                         # probes open the day
                turns += [LTurn(s) for s in told.get(day, [])]
            for _ in range(rng.randint(lo, hi)):
                turns.append(LTurn(line(rng, rng.choice(life.chatter), avoid)))
            # facts and probes sit among the chatter, not always first
            head, rest = turns[:1], turns[1:]
            rng.shuffle(rest)
            events.append(Conversation(day, hour, head + rest))
        restart = life.restart_every > 0 and day % life.restart_every == 0
        events.append(Night(day, sleep=True, restart=restart, books=books.get(day, {})))
    return Schedule(life, days, events)
