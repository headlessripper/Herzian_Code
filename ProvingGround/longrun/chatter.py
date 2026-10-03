"""Ordinary chatter: the everyday talk that facts have to survive among.

Seeded, so the same life gets the same chatter. It never uses names or places
that a life's facts are about (the caller passes them as `avoid`)."""
from __future__ import annotations

import random
import re

_NAMES = ["Tunde", "Amaka", "Kemi", "Femi", "Ngozi", "Ifeanyi", "Zainab", "Chinedu", "Bola", "Musa"]
_PLACES = ["the market", "church", "the office", "the gym", "my friend's house", "the bank", "the mall"]
_FOODS = ["egusi soup", "suya", "fried plantain", "pepper soup", "moi moi", "akara", "pounded yam"]
_THINGS = ["a new phone case", "some headphones", "a blue shirt", "a book about chess", "running shoes"]

TEMPLATES = {
    "weather": ["It's been raining all morning here.", "The heat today is something else.",
                "Cloudy again, I think a storm is coming.", "Lovely cool evening for once."],
    "food": ["I had {food} for lunch today.", "Thinking of making {food} tonight.",
             "{name} brought {food} to work, it was great.", "I'm hungry, maybe {food}."],
    "work": ["Long day at work, so many meetings.", "{name} at work got promoted today.",
             "Deadline tomorrow, I'm a bit stressed.", "Work was quiet today, finally."],
    "plans": ["I might go to {place} later.", "Planning to see {name} this weekend.",
              "Need to stop by {place} tomorrow.", "Thinking about buying {thing}."],
    "family": ["{name} called me today, we talked for an hour.", "My cousin {name} is visiting soon.",
               "Family lunch on Sunday as usual."],
    "music": ["I've had the same song stuck in my head all day.", "Went to a small concert at {place}.",
              "Trying to learn the guitar again."],
}


def stylize(text: str, style: str) -> str:
    """How a person writes. casual: lowercase, no apostrophes, "u"/"ur", no full stop."""
    if style != "casual":
        return text
    t = text.lower().replace("'", "").replace("’", "")
    t = re.sub(r"\byou\b", "u", t)
    t = re.sub(r"\byour\b", "ur", t)
    t = re.sub(r"\bare\b", "r", t)
    return t.rstrip(".")


def line(rng: random.Random, topic: str, avoid: set[str] = frozenset()) -> str:
    pool = TEMPLATES.get(topic) or TEMPLATES["weather"]
    lowered = {a.lower() for a in avoid}
    for _ in range(20):
        t = rng.choice(pool).format(name=rng.choice(_NAMES), place=rng.choice(_PLACES),
                                    food=rng.choice(_FOODS), thing=rng.choice(_THINGS))
        if not any(a in t.lower() for a in lowered):
            return t
    return "Not much happening today."
