"""The people a practice partner plays."""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import yaml

PERSONAS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "personas")


@dataclass
class PFact:
    id: str
    day: int
    say: str
    ask: str
    answer: str


@dataclass
class Persona:
    id: str
    name: str
    about: str
    style: str = "plain"
    weight: float = 1.0
    greeting: str = ""
    events: dict[int, str] = field(default_factory=dict)
    facts: list[PFact] = field(default_factory=list)

    def today(self, day: int) -> list[str]:
        """What has happened in their life up to `day` (the latest three)."""
        return [self.events[d] for d in sorted(self.events) if d <= day][-3:]

    def system_prompt(self, day: int) -> str:
        how = ("You type casually: all lowercase, no apostrophes, 'u' for you, little punctuation."
               if self.style == "casual" else "You write in plain, complete sentences.")
        life = "; ".join(self.today(day)) or "an ordinary day"
        return (f"You are {self.name}. {self.about} You are chatting by text with Alpha, a synthetic mind "
                f"you have talked with before. Lately: {life}. Write ONLY your own next message, one or two "
                f"short sentences, about your life, your day, or what Alpha just said. {how} Never write "
                f"Alpha's replies, never use labels like 'Alpha:', never mention being an AI or a role.")


def load_persona(path: str) -> Persona:
    with open(path, encoding="utf-8") as f:
        d = yaml.safe_load(f)
    return Persona(id=str(d["id"]), name=str(d["name"]), about=str(d.get("about", "")),
                   style=str(d.get("style", "plain")), weight=float(d.get("weight", 1.0)),
                   greeting=str(d.get("greeting", f"Hi Alpha, it's {d['name']}.")),
                   events={int(e["day"]): str(e["text"]) for e in d.get("events") or []},
                   facts=[PFact(str(x["id"]), int(x["day"]), str(x["say"]), str(x["ask"]), str(x["answer"]))
                          for x in d.get("facts") or []])


def load_personas(directory: str = PERSONAS_DIR, ids: list[str] | None = None) -> list[Persona]:
    out = [load_persona(os.path.join(directory, n)) for n in sorted(os.listdir(directory)) if n.endswith(".yaml")]
    return [p for p in out if ids is None or p.id in ids]
