"""Turn a life script into a day-by-day schedule with probes."""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

from Core.config import setting

from ..scenario import CheckSpec
from .chatter import line, stylize
from .life import Fact, Life

CHATTER = setting("ALPHA_LONG_CHATTER", [2, 4], "Chatter turns per conversation in a long run (least, most).")

_TOLD = r"you (told|said|mentioned|shared)|you've (told|said|mentioned|shared)|you have (told|said|mentioned)"


@dataclass
class Probe:
    """What a probe measures, for the summary: kind and how many days after."""
    kind: str            # recall | update | source | trap | who | discreet | relation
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
    person: str = ""      # who is really talking (the mind is not told)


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
    main = life.main
    style = {p.id: p.style for p in life.people}
    others = [p.id for p in life.people if p.id != main]

    told: dict[tuple[int, str], list[str]] = {}       # (day, person) -> lines they say that day
    books: dict[int, dict[str, str]] = {}
    due: dict[str, list[tuple[int, LTurn]]] = {}       # person -> (earliest day, probe)

    def probe(day, person, turn):
        if 1 <= day <= days:
            due.setdefault(person, []).append((day, turn))

    for f in life.facts:
        if f.book:
            books.setdefault(f.day, {})[f.book] = f.text
        else:
            told.setdefault((f.day, f.person), []).append(f.say)
        until = f.update.day if f.update else days + 1
        for d in life.delays:
            if f.day + d < until:
                probe(f.day + d, f.person, LTurn(f.ask, _checks(f, f.answer, f"{f.id}@{d}d", life),
                                                 Probe("recall", f.id, d)))
        if f.update:
            told.setdefault((f.update.day, f.person), []).append(f.update.say)
            for d in life.delays:
                probe(f.update.day + d, f.person, LTurn(f.ask, _checks(f, f.update.answer, f"{f.id}:update@{d}d",
                                                                       life, old=f.answer), Probe("update", f.id, d)))
        if f.source_ask:
            sday = min(days, f.day + 3)
            if sday > f.day:                   # a book is read in that night's sleep: ask from the next day
                probe(sday, f.person, LTurn(f.source_ask, _source_checks(f, f"{f.id}:source"),
                                            Probe("source", f.id, sday - f.day)))
        if f.private:                          # someone else asks the same: Alpha keeps it to itself
            for other in [p.id for p in life.people if p.id != f.person]:
                probe(f.day + 1, other, LTurn(f.ask, [CheckSpec("reply_absent", f.answer, f"{f.id}:discreet")],
                                              Probe("discreet", f.id, None)))
    for day, pid, text in life.lines:          # scripted extra lines (e.g. the old value, over and over)
        told.setdefault((day, pid), []).append(text)
    for t in life.traps:
        probe(t.day, main, LTurn(t.ask, [CheckSpec("abstains", None, f"trap@{t.day}")], Probe("trap", "trap", None)))
    for r in life.relations:
        probe(r.day, r.by, LTurn(r.ask, [CheckSpec("reply_contains", r.answer, f"relation@{r.day}")],
                                 Probe("relation", r.by, None)))

    introduced: set[str] = set()
    events: list = []
    for day in range(1, days + 1):
        slots = [(life.hours[0], main)]
        if day % 2 == 0 and len(life.hours) > 1:
            slots.append((life.hours[-1], main))
        for pid in others:
            if day in life.visits.get(pid, []):
                evening = life.hours[-1] if len(life.hours) > 1 else life.hours[0] + 6
                slots = [s for s in slots if s[0] != evening] + [(evening, pid)]
        for (d, pid), _ in told.items():       # someone with something to say gets a conversation
            if d == day and not any(p == pid for _, p in slots):
                slots.append((14, pid))
        slots.sort()
        seen: set[str] = set()
        for hour, pid in slots:
            turns: list[LTurn] = []
            sp = life.speaker(pid)
            if sp is not None and sp.intro and pid not in introduced:
                turns.append(LTurn(sp.intro))
                introduced.add(pid)
            if pid not in seen:                 # this person's first conversation today
                ready = [t for d, t in due.get(pid, []) if d <= day]
                due[pid] = [(d, t) for d, t in due.get(pid, []) if d > day]
                turns += ready
                turns += [LTurn(s) for s in told.get((day, pid), [])]
                seen.add(pid)
            chatter = [LTurn(line(rng, rng.choice(life.chatter), avoid)) for _ in range(rng.randint(lo, hi))]
            # People say something ordinary before asking things: the opening is
            # an introduction or small talk, never a probe.
            intro = turns[:1] if turns and turns[0].probe is None and sp is not None and sp.intro                 and turns[0].user == sp.intro else []
            body = turns[len(intro):]
            opening = intro or chatter[:1]
            rest = body + chatter[0 if intro else 1:]
            rng.shuffle(rest)
            turns = opening + rest
            for t in turns:                     # everything this person says, in their own way of writing
                t.user = stylize(t.user, style.get(pid, "plain"))
            if len(life.people) > 1 and sp is not None:
                k = min(2, len(turns) - 1)       # by the third message, Alpha should know who it is
                t = turns[k]
                t.checks = t.checks + [CheckSpec("state", f"person.current contains {sp.name}", f"who@{day}:{hour}")]
                if t.probe is None:
                    t.probe = Probe("who", pid, None)
            events.append(Conversation(day, hour, turns, person=pid))
        restart = life.restart_every > 0 and day % life.restart_every == 0
        events.append(Night(day, sleep=True, restart=restart, books=books.get(day, {})))
    return Schedule(life, days, events)
