"""A life script: who the person is and what they tell Alpha, when."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import yaml

from Core.config import setting

DAYS = setting("ALPHA_LONG_DAYS", 30, "Days a long-run life lasts unless the script or --days says otherwise.")
RESTART_EVERY = setting("ALPHA_LONG_RESTART_EVERY", 5, "Days between restarts of the mind in a long run.")
LIVES_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "lives")


class LifeError(ValueError):
    """A life script that cannot be lived as written."""


@dataclass
class Update:
    day: int
    say: str
    answer: str


@dataclass
class Fact:
    id: str
    day: int
    ask: str
    answer: str
    say: str = ""                     # told in conversation (or empty when read)
    update: Update | None = None
    rival: str | None = None          # another fact's id whose answer must not be given instead
    book: str | None = None           # read in this library file instead of told
    text: str = ""                    # the book's text
    source_ask: str | None = None     # "where did you learn ...?" question
    person: str = ""                  # who tells it (15-C); "" = the life's main person
    private: bool = False             # the other person later asks too, and must not be told


@dataclass
class Speaker:
    id: str
    name: str
    style: str = "plain"              # plain | casual
    intro: str = ""                   # said once, at their first conversation


@dataclass
class Relation:
    day: int
    by: str
    ask: str
    answer: str


@dataclass
class Trap:
    day: int
    ask: str


@dataclass
class Life:
    id: str
    days: int
    chatter: list[str]
    hours: list[int]
    facts: list[Fact]
    traps: list[Trap] = field(default_factory=list)
    delays: list[int] = field(default_factory=lambda: [1, 3, 7, 14, 30])
    restart_every: int = RESTART_EVERY
    people: list[Speaker] = field(default_factory=list)       # 15-C: who shares the laptop
    visits: dict[str, list[int]] = field(default_factory=dict)  # person id -> days they talk
    relations: list[Relation] = field(default_factory=list)
    lines: list[tuple[int, str, str]] = field(default_factory=list)   # (day, person, text): scripted extra lines

    @property
    def main(self) -> str:
        return self.people[0].id if self.people else ""

    def speaker(self, pid: str) -> Speaker | None:
        return next((p for p in self.people if p.id == pid), None)

    def fact(self, fid: str) -> Fact:
        for f in self.facts:
            if f.id == fid:
                return f
        raise LifeError(f"no fact {fid!r}")


def parse_life(d: dict) -> Life:
    try:
        facts = []
        for f in d["facts"]:
            up = f.get("update")
            read = f.get("read") or {}
            facts.append(Fact(id=str(f["id"]), day=int(f["day"]), ask=str(f["ask"]), answer=str(f["answer"]),
                              say=str(f.get("say", "")),
                              update=Update(int(up["day"]), str(up["say"]), str(up["answer"])) if up else None,
                              rival=f.get("rival"), book=read.get("book"), text=str(read.get("text", "")),
                              source_ask=f.get("source_ask"), person=str(f.get("person", "")),
                              private=bool(f.get("private", False))))
        person = d.get("person") or {}
        life = Life(id=str(d["id"]), days=int(d.get("days", DAYS)),
                    chatter=list(person.get("chatter") or ["weather", "food", "work", "plans"]),
                    hours=[int(h) for h in (person.get("hours") or [9, 20])],
                    facts=facts, traps=[Trap(int(t["day"]), str(t["ask"])) for t in d.get("traps") or []],
                    delays=[int(x) for x in d.get("delays") or [1, 3, 7, 14, 30]],
                    restart_every=int(d.get("restart_every", RESTART_EVERY)),
                    people=[Speaker(str(p["id"]), str(p["name"]), str(p.get("style", "plain")), str(p.get("intro", "")))
                            for p in d.get("people") or []],
                    visits={str(v["person"]): [int(x) for x in v["days"]] for v in d.get("visits") or []},
                    relations=[Relation(int(r["day"]), str(r["by"]), str(r["ask"]), str(r["answer"]))
                               for r in d.get("relations") or []],
                    lines=[(int(x["day"]), str(x.get("person", "")), str(x["say"])) for x in d.get("lines") or []])
    except (KeyError, TypeError, ValueError) as e:
        raise LifeError(f"bad life script: {e}") from e
    ids = [f.id for f in life.facts]
    pids = {p.id for p in life.people}
    for f in life.facts:
        if f.person and f.person not in pids:
            raise LifeError(f"fact {f.id!r}: unknown person {f.person!r}")
        if not f.person:
            f.person = life.main
    life.lines = [(d, p or life.main, t) for d, p, t in life.lines]
    for f in life.facts:
        if not f.say and not f.book:
            raise LifeError(f"fact {f.id!r} is neither said nor read")
        if f.rival and f.rival not in ids:
            raise LifeError(f"fact {f.id!r}: unknown rival {f.rival!r}")
    return life


def load_life(name_or_path: str) -> Life:
    path = name_or_path if os.path.exists(name_or_path) else os.path.join(LIVES_DIR, f"{name_or_path}.yaml")
    with open(path, encoding="utf-8") as f:
        return parse_life(yaml.safe_load(f))
