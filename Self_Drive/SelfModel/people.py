"""People: who Alpha knows, and who it is talking to now (Phase 15-C).

Person recognition (Bruce & Young, 1986): familiar cues (a name said, a way of
writing) activate a person's identity, and with it what Alpha knows of them.
Evidence accumulates over a conversation into a probability over the people
Alpha knows plus "someone new"; when it is unsure, it asks. What each person
told Alpha is theirs: the workspace keeps their memories, model and fears
apart and is discreet about them."""
from __future__ import annotations

import json
import logging
import math
import os
import re
import shutil
from dataclasses import dataclass, field

from Core import clock
from Core.config import setting

from .style import StyleStats, features

log = logging.getLogger("alpha.cognition")

PRIOR_LAST = setting("ALPHA_PEOPLE_PRIOR_LAST", 0.85,
                     "Share of the opening belief given to the people Alpha knows (the rest: someone new).")
PRIOR_RECENCY = setting("ALPHA_PEOPLE_PRIOR_RECENCY", 0.6,
                        "Of that, how much goes to whoever spoke last; the rest by how often each person talks.")
SWITCH_P = setting("ALPHA_PEOPLE_SWITCH_P", 0.7, "Belief another known person needs before Alpha takes them to be talking.")
SURE_P = setting("ALPHA_PEOPLE_SURE_P", 0.6, "Belief below which Alpha asks who it is talking to.")
LEARN_P = setting("ALPHA_PEOPLE_LEARN_P", 0.9, "Belief needed before a message teaches that person's writing style.")
STYLE_WEIGHT = setting("ALPHA_PEOPLE_STYLE_WEIGHT", 1.0, "How much the way a message is written counts as evidence.")
STYLE_MIN = setting("ALPHA_PEOPLE_STYLE_MIN", 3, "Messages a writing profile needs before it counts as evidence.")
CONFIDE_P = setting("ALPHA_PEOPLE_CONFIDE_P", 0.8,
                    "Belief in who is talking needed before anything they (or anyone) confided comes up.")
NEW_PRIOR = setting("ALPHA_PEOPLE_NEW_PRIOR", 0.05, "Belief, as a conversation starts, that it is someone new.")
CONTRADICT_WEIGHT = setting("ALPHA_PEOPLE_CONTRADICT_WEIGHT", 0.8,
                            "How much a broken belief about the speaker counts against it being them.")
NEW = "new"
_NOT_NAMES = frozenset("""i im it its this that here there just back home fine good okay ok tired sorry sure
not so very really still also new done ready hungry happy sad bored busy free alpha the a an""".split())
# the phrase in any case ("I'm", "i'm"), the name capitalised ("I'm tired" is no name)
_NAME_RULES = (re.compile(r"\b(?i:i'm|i am|im|it's|its|this is|my name is|call me)\s+([A-Z][a-z]{1,20})\b"),
               re.compile(r"^\s*(?i:hey|hi|hello)?[,! ]*([A-Z][a-z]{1,20})\s+here\b"))
_OTHER = re.compile(r"\b(this is (his|her|their|nate'?s?|my) |not (him|her)\b|someone else|"
                    r"(his|her) (brother|sister|friend|son|daughter|wife|husband|cousin|mum|dad|mother|father)\b|"
                    r"using (his|her|their) (laptop|computer|phone))", re.IGNORECASE)


def said_name(text: str) -> str | None:
    """A name the speaker gives for themselves, by phrase rules."""
    for rule in _NAME_RULES:
        m = rule.search(text or "")
        if m and m.group(1).lower() not in _NOT_NAMES:
            return m.group(1)
    return None


def introduces(text: str, name: str) -> bool:
    """The text gives `name` as the speaker's own ("its tobi", "I'm Ada",
    "Tobi here"), not just mentions it ("dont tell nate", "nates brother")."""
    n = re.escape((name or "").strip())
    if not n:
        return False
    return bool(re.search(rf"\b(i'?m|i am|it'?s|this is|my name is|call me|me,?)\s+{n}\b|^\W*(hey|hi|hello)?\W*{n}\s+here\b",
                          text or "", re.IGNORECASE))


_CONFIDED = re.compile(r"\b(between us|between you and me|don'?t tell|dont tell|keep (this|it) (to yourself|secret|"
                       r"between)|it'?s a secret|its a secret|secret|in confidence|private(ly)?|nobody knows)\b",
                       re.IGNORECASE)


def confided(text: str) -> bool:
    """Said in confidence ("between us", "don't tell Nate", "it's a secret")."""
    return bool(_CONFIDED.search(text or ""))


def says_other(text: str) -> bool:
    """The speaker says they are someone other than who Alpha may think."""
    return bool(_OTHER.search(text or ""))


@dataclass
class Person:
    id: str
    name: str | None = None
    aliases: list[str] = field(default_factory=list)
    relations: list[str] = field(default_factory=list)
    created: float = 0.0
    last_seen: float = 0.0
    style: StyleStats = field(default_factory=StyleStats)
    turns: int = 0                     # messages from them (how often they talk)

    def known_as(self, name: str) -> bool:
        n = (name or "").strip().lower()
        return bool(n) and (n == (self.name or "").lower() or n in (a.lower() for a in self.aliases))

    def label(self) -> str:
        return self.name or "someone you don't know yet"


@dataclass
class Recognition:
    person: str
    p: float
    switched: bool = False
    ask: bool = False
    new_person: bool = False


class People:
    def __init__(self, path: str | None = None):
        self.path = path
        self.people: dict[str, Person] = {}
        self.current: str | None = None
        self.belief: dict[str, float] = {}
        self._asked = False
        self._named = False                # named themselves this conversation

    # ---- registry --------------------------------------------------------------
    def dir_for(self, pid: str) -> str | None:
        if not self.path:
            return None
        d = os.path.join(os.path.dirname(self.path), "people", pid)
        os.makedirs(d, exist_ok=True)
        return d

    def file_for(self, pid: str, name: str) -> str | None:
        d = self.dir_for(pid)
        return os.path.join(d, name) if d else None

    def add(self, name: str | None = None) -> Person:
        n = 1 + max([int(k[1:]) for k in self.people if k[1:].isdigit()] or [0])
        p = Person(id=f"p{n}", name=name, created=clock.now(), last_seen=clock.now())
        self.people[p.id] = p
        return p

    def find(self, name: str) -> Person | None:
        return next((p for p in self.people.values() if p.known_as(name)), None)

    def name_of(self, pid: str | None) -> str:
        p = self.people.get(pid or "")
        return p.label() if p else "someone"

    def relate(self, pid: str, relation: str) -> None:
        p = self.people.get(pid)
        r = (relation or "").strip()
        if p is not None and r and r.lower() not in (x.lower() for x in p.relations):
            p.relations.append(r[:80])

    def directory(self) -> list[str]:
        """Who Alpha knows: names and relations only, never what they confided."""
        out = []
        for p in sorted(self.people.values(), key=lambda q: q.created):
            if p.name:
                out.append(p.name + (f": {', '.join(p.relations)}" if p.relations else ""))
        return out

    # ---- a conversation ----------------------------------------------------------
    def begin(self) -> None:
        """A new conversation: who is it likely to be? Whoever spoke last, and
        whoever talks most (a household's main user is not a stranger each
        morning because someone else had the evening)."""
        known = list(self.people)
        self._asked = self._named = False
        if not known:
            self.belief = {NEW: 1.0}
            return
        last = self.current if self.current in self.people else max(known, key=lambda k: self.people[k].last_seen)
        total = sum(self.people[k].turns + 1 for k in known)
        mass = 1.0 - NEW_PRIOR
        self.belief = {k: mass * (PRIOR_RECENCY * (k == last) + (1 - PRIOR_RECENCY) * (self.people[k].turns + 1) / total)
                       for k in known}
        self.belief[NEW] = NEW_PRIOR
        self.current = max(known, key=self.belief.get)

    def observe(self, text: str, name: str | None = None, other: bool = False,
                contradicts: float = 0.0, relation: str | None = None) -> Recognition:
        """Update who is talking from one message; returns the decision."""
        if not self.belief:
            self.begin()
        # A name from the appraisal counts only if the text gives it as the
        # speaker's own: "dont tell nate" mentions Nate, it is not Nate talking.
        if name and not introduces(text, name):
            name = None
        name = name or said_name(text)
        strong_other = says_other(text)            # the words say so
        weak_other = other and not strong_other     # only the appraisal thinks so
        x = features(text)
        prev = self.current
        new_person = False
        if name:
            p = self.find(name)
            if p is None:
                # a provisional newcomer taking a name keeps their identity
                cur = self.people.get(self.current or "")
                if cur is not None and cur.name is None and self.belief.get(cur.id, 0) >= SURE_P:
                    cur.name, p = name, cur
                else:
                    p, new_person = self.add(name), True
            self.belief = {p.id: 0.99, NEW: 0.01}
            self.current, self._named = p.id, True
        else:
            if (strong_other or weak_other) and self.current in self.belief:
                self.belief[self.current] *= 0.1 if strong_other else 0.5
                self.belief[NEW] = self.belief.get(NEW, 0.0) + (0.5 if strong_other else 0.1)
                self._norm()
            if contradicts > 0 and self.current in self.belief:
                # evidence against them, weighed against the alternatives (Bayes):
                # with nobody else likely, a changed life is likelier than a stranger
                self.belief[self.current] *= max(0.05, 1.0 - CONTRADICT_WEIGHT * contradicts)
                self._norm()
            self._style_evidence(x)
            top = max(self.belief, key=self.belief.get)
            if top == NEW and self.belief[NEW] >= SWITCH_P:
                cur = self.people.get(self.current or "")
                if cur is None or cur.name is not None:      # a stranger: a provisional person
                    p = self.add(None)
                    new_person = True
                    self.belief = {p.id: self.belief[NEW], **{k: v for k, v in self.belief.items() if k != NEW},
                                   NEW: 0.01}
                    self._norm()
                    self.current = p.id
            elif top != NEW and top != self.current and (
                    self.belief[top] >= SWITCH_P
                    or (self.belief.get(self.current, 0.0) < SURE_P and self.belief[top] > 2 * self.belief.get(self.current, 0.0))):
                self.current = top                 # sure of them, or at least far likelier than who we assumed
        p_cur = self.belief.get(self.current, 0.0)
        cur = self.people.get(self.current or "")
        stranger = cur is None or (cur.name is None and len(self.people) > 1)   # not the only person ever
        ask = not self._named and not self._asked and (p_cur < SURE_P or stranger)
        if ask:
            self._asked = True
        person = self.people.get(self.current or "")
        if person is not None:
            person.last_seen = clock.now()
            person.turns += 1
            if self._named or p_cur >= LEARN_P:
                person.style.add(x)
            if relation:
                self.relate(person.id, relation)
        return Recognition(self.current or NEW, p_cur, switched=prev is not None and prev != self.current,
                           ask=ask, new_person=new_person)

    def confident(self) -> bool:
        """Sure enough of who is talking to bring up what they confided."""
        return self.current in self.people and self.belief.get(self.current, 0.0) >= CONFIDE_P

    def fairly_sure(self) -> bool:
        """Sure enough to bring up their ordinary memories (not their confidences)."""
        return self.current in self.people and self.belief.get(self.current, 0.0) >= SURE_P

    def _style_evidence(self, x) -> None:
        if STYLE_WEIGHT <= 0 or not any(p.style.n >= STYLE_MIN for p in self.people.values()):
            return
        broad = StyleStats(2, [0.5] * len(x), [0.25] * len(x))      # an unknown writer: anything goes
        ll = {NEW: broad.loglik(x)}
        for p in self.people.values():                 # a person without a profile is an unknown writer too
            ll[p.id] = p.style.loglik(x) if p.style.n >= STYLE_MIN else ll[NEW]
        top = max(ll.values())
        for k, v in ll.items():
            self.belief[k] = self.belief.get(k, 0.0) * math.exp(STYLE_WEIGHT * len(x) * (v - top) / 4.0)
        self._norm()

    def _norm(self) -> None:
        s = sum(self.belief.values()) or 1.0
        self.belief = {k: v / s for k, v in self.belief.items()}

    # ---- persistence ---------------------------------------------------------------
    def to_dict(self) -> dict:
        return {"current": self.current,
                "people": [{"id": p.id, "name": p.name, "aliases": p.aliases, "relations": p.relations,
                            "created": p.created, "last_seen": p.last_seen, "style": p.style.to_dict(),
                            "turns": p.turns}
                           for p in self.people.values()]}

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump(self.to_dict(), f, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("people save failed: %s", e)

    @classmethod
    def load(cls, path: str) -> "People":
        ppl = cls(path)
        try:
            with open(path, encoding="utf-8") as f:
                d = json.load(f)
            for r in d.get("people", []):
                ppl.people[r["id"]] = Person(id=r["id"], name=r.get("name"), aliases=list(r.get("aliases") or []),
                                             relations=list(r.get("relations") or []),
                                             created=float(r.get("created", 0.0)),
                                             last_seen=float(r.get("last_seen", 0.0)),
                                             style=StyleStats.from_dict(r.get("style")),
                                             turns=int(r.get("turns", 0)))
            ppl.current = d.get("current")
        except FileNotFoundError:
            pass
        except Exception as e:
            log.error("people load failed: %s", e)
        return ppl

    def migrate(self, state_dir: str, user_model_file: str, aversion_file: str, memory=None) -> str | None:
        """Phase 15-C, once: the one "user" Alpha knew becomes the first person.
        Their user model and fear marks move into their own folder and their
        lived memories are relabelled. Returns the person's id (None if nothing to do).
        Lived memories still marked "user" (written by a machine running older
        code) are relabelled to the first person every time."""
        if self.people:
            first = min(self.people.values(), key=lambda q: q.created).id
            self._relabel(memory, first)
            self._merge_user_model(user_model_file, first)
            return None
        p = self.add(None)
        self.current = p.id
        for src, name in ((user_model_file, "user_model.json"), (aversion_file, "aversion.json")):
            dst = self.file_for(p.id, name)
            if dst and os.path.exists(src) and not os.path.exists(dst):
                shutil.copy2(src, dst)
        try:
            from .user_model import UserModel
            um = UserModel.load(self.file_for(p.id, "user_model.json")) if self.path else None
            names = [r["text"] for r in (um._facts if um else []) if r.get("kind") == "name"]
            if names:
                p.name = names[-1]
        except Exception as e:
            log.debug("migrated person has no name yet: %s", e)
        self._relabel(memory, p.id)
        self.save()
        return p.id

    def _merge_user_model(self, src: str, pid: str) -> int:
        """Facts written to the shared user model by a machine still on older
        code (the Dell, until it pulls) join the first person's model. Returns
        how many were new."""
        dst = self.file_for(pid, "user_model.json")
        if not dst or not src or not os.path.exists(src):
            return 0
        try:
            from .user_model import UserModel
            old, mine = UserModel.load(src), UserModel.load(dst)
            have = {(r.get("kind"), (r.get("text") or "").lower()) for r in mine._facts if isinstance(r, dict)}
            new = [r for r in old._facts if isinstance(r, dict)
                   and (r.get("kind"), (r.get("text") or "").lower()) not in have]
            if new:
                mine._facts.extend(new)
                mine.save()
            return len(new)
        except Exception as e:
            log.error("merging the shared user model failed: %s", e)
            return 0

    @staticmethod
    def _relabel(memory, pid: str) -> None:
        if memory is None:
            return
        try:
            memory.storage.conn.execute("UPDATE observations SET person=? WHERE person='user'", (pid,))
            memory.storage.conn.commit()
        except Exception as e:
            log.error("relabelling lived memories failed: %s", e)
