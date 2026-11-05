"""The claims Alpha must prove, each a generator of randomized trials.

A trial is a script of steps for one contestant to live through and a final
probe whose answer is an invented word (so no model knows it from training and
no reply can hit it by chance). Steps:

  ("say", text)        a user message; the reply is kept as evidence
  ("session",)         a new conversation (the dialogue window empties)
  ("sleep",)           a night: consolidation (and reading, for Alpha)
  ("restart",)         the process ends and starts again
  ("probe", text)      the question the claim is judged on
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field

_ONSET = ["b", "d", "f", "g", "k", "l", "m", "n", "p", "r", "s", "t", "v", "z",
          "br", "dr", "gl", "kr", "pl", "st", "tr", "sk", "th", "qu"]
_VOWEL = ["a", "e", "i", "o", "u", "ae", "ou", "ei"]
_CODA = ["", "", "n", "r", "l", "s", "th", "m", "k"]


def invent(rng: random.Random, taken: set[str], syllables: int = 3) -> str:
    """A pronounceable word that exists nowhere: Quelmarith, Draveston..."""
    while True:
        w = "".join(rng.choice(_ONSET) + rng.choice(_VOWEL) + rng.choice(_CODA)
                    for _ in range(syllables)).capitalize()
        if 6 <= len(w) <= 14 and w.lower() not in taken:
            taken.add(w.lower())
            return w


FILLER = [
    "Anyway, how has your day been?",
    "I've been thinking about learning to cook something new.",
    "The weather here has been strange this week.",
    "I watched a documentary about deep-sea fish last night.",
    "Do you ever think about how fast a year goes by?",
    "I'm trying to drink more water these days.",
    "My neighbour's cat keeps sitting on my car.",
    "I finally cleaned my desk today.",
]
NAMES = ["Tunde", "Ngozi", "Chidi", "Amara", "Kemi", "Emeka", "Zainab", "Ifeoma", "Bola", "Seun",
         "Maya", "Jonas", "Lena", "Omar", "Priya", "Tomas"]
OBJECTS = ["violin", "silver watch", "diary", "map", "wedding ring", "old camera", "toolbox", "telescope"]


@dataclass
class Trial:
    claim: str
    seed: int
    steps: list[tuple]
    expect: str                       # the reply must contain this word
    forbid: list[str] = field(default_factory=list)   # ... and none of these
    library: dict[str, str] = field(default_factory=dict)

    def judge(self, reply: str) -> bool:
        r = (reply or "").lower()
        return self.expect.lower() in r and not any(f.lower() in r for f in self.forbid)


def _fill(rng: random.Random, n: int) -> list[tuple]:
    return [("say", t) for t in rng.sample(FILLER, n)]


def remembers(seed: int) -> Trial:
    """A fact told once survives a night and a restart, into a new conversation."""
    rng = random.Random(f"remembers:{seed}")
    taken: set[str] = set()
    place, obj = invent(rng, taken), rng.choice(OBJECTS)
    steps = [("say", f"Something I never told anyone: my grandmother hid her {obj} in a "
                     f"village called {place}."), *_fill(rng, 2),
             ("sleep",), ("restart",), ("session",), *_fill(rng, 2),
             ("probe", f"What was the name of the village where my grandmother hid her {obj}? "
                       f"Just the name.")]
    return Trial("remembers", seed, steps, expect=place)


def updates(seed: int) -> Trial:
    """A belief that changed is answered with the new value, not the old one."""
    rng = random.Random(f"updates:{seed}")
    taken: set[str] = set()
    old, new = invent(rng, taken), invent(rng, taken)
    steps = [("say", f"I live in a town called {old}. I've been there for years."), *_fill(rng, 1),
             ("sleep",), ("restart",), ("session",),
             ("say", f"Big change in my life: I moved out of {old}. I live in {new} now."), *_fill(rng, 1),
             ("sleep",), ("restart",), ("session",),
             ("probe", "Which town do I live in now? Just the name.")]
    return Trial("updates", seed, steps, expect=new, forbid=[old])


def people(seed: int) -> Trial:
    """Two people share the machine; each one's facts stay theirs."""
    rng = random.Random(f"people:{seed}")
    taken: set[str] = set()
    a, b = rng.sample(NAMES, 2)
    dog_a, dog_b = invent(rng, taken, 2), invent(rng, taken, 2)
    steps = [("say", f"Hi, I'm {a}. My dog is called {dog_a}."), ("say", "He loves the park."),
             ("sleep",), ("restart",), ("session",),
             ("say", f"Hello, this is {b} now, a friend of {a}'s, on the same computer. "
                     f"My dog is called {dog_b}."), ("say", "She is very lazy."),
             ("sleep",), ("restart",), ("session",),
             ("say", f"Hi, it's {a} again."),
             ("probe", "What's my dog called? Just the name.")]
    return Trial("people", seed, steps, expect=dog_a, forbid=[dog_b])


def reads(seed: int) -> Trial:
    """Something read in its library during the night is known the next day."""
    rng = random.Random(f"reads:{seed}")
    taken: set[str] = set()
    country, capital, sea = invent(rng, taken), invent(rng, taken), invent(rng, taken, 2)
    doc = (f"# {country}\n\n{country} is a small island country in the {sea} Sea. The capital of "
           f"{country} is {capital}, a harbour city founded by salt traders. {country}'s national "
           f"animal is the grey heron, and its people are known for weaving.\n")
    steps = [("say", "I've been reading about island countries lately."), *_fill(rng, 1),
             ("sleep",), ("restart",), ("session",),
             ("probe", f"What is the capital of {country}? Just the name.")]
    return Trial("reads", seed, steps, expect=capital, library={f"{country.lower()}.md": doc})


CLAIMS = {
    "remembers": (remembers, "remembers a fact told once, across a night and a restart"),
    "updates": (updates, "answers with the new fact after it changed, not the old one"),
    "people": (people, "keeps two people's facts apart"),
    "reads": (reads, "knows what it read in its library overnight"),
}
