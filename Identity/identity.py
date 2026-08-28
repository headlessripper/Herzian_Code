"""
Identity - Alpha's self. Ties personality, values, temperament, a name and a
short self-concept into one object that is:

  * generated once from a random seed (so every Alpha is a unique individual,
    the way no two people share a personality),
  * persistent (saved to disk - Alpha is born once and stays that person across
    runs, rather than being reborn each launch),
  * causal (its temperament tunes the cognitive loop; its persona colors how it
    speaks - see `system_prompt` and `apply_to_mind`).

The seed is the "genome": the single number from which the whole individual is
deterministically unfolded. Reuse the seed, get the same person; omit it, and a
fresh random person is born and the seed is recorded so they can be recreated.
"""

from __future__ import annotations

import json
import os
import random
import time
from dataclasses import dataclass, field

from .naming import generate_name
from .temperament import Temperament
from .traits import BigFive, describe_trait
from .values import sample_values, top_values


@dataclass
class Identity:
    seed: int
    name: str
    traits: BigFive
    values: dict[str, float]
    temperament: Temperament
    born_at: float = field(default_factory=time.time)
    tagline: str = ""
    persona: str = ""
    manner: str = ""
    self_narrative: str = ""

    # ---- birth ------------------------------------------------------------
    @classmethod
    def generate(cls, seed: int | None = None, llm=None) -> "Identity":
        """Unfold a complete, unique individual from a seed (random if omitted).
        With an `llm`, the self-concept (persona/manner/self_narrative) is unfolded
        by the model; without one, those stay empty and the mechanical persona is
        used. The genome itself is always deterministic in `seed`."""
        if seed is None:
            seed = random.SystemRandom().randrange(2**63)
        rng = random.Random(seed)
        traits = BigFive.sample(rng)
        name = generate_name(rng)
        values = sample_values(traits, rng)
        temperament = Temperament.from_traits(traits)
        ident = cls(
            seed=seed, name=name, traits=traits, values=values,
            temperament=temperament,
        )
        ident.tagline = ident._make_tagline()
        if llm is not None:
            from .self_concept import unfold
            self_fields = unfold(ident, llm)
            ident.persona = self_fields.get("persona", "")
            ident.manner = self_fields.get("manner", "")
            ident.self_narrative = self_fields.get("self_narrative", "")
        return ident

    def _make_tagline(self) -> str:
        d = self.traits.dominant(2)
        parts = [describe_trait(t, getattr(self.traits, t)) for t in d]
        lead = top_values(self.values, 1)[0]
        return f"{', '.join(parts)}; driven by {lead[1]}."

    # ---- persistence ("born once") ---------------------------------------
    def to_dict(self) -> dict:
        return {
            "seed": self.seed,
            "name": self.name,
            "traits": self.traits.as_dict(),
            "values": self.values,
            "temperament": self.temperament.as_dict(),
            "born_at": self.born_at,
            "tagline": self.tagline,
            "persona": self.persona,
            "manner": self.manner,
            "self_narrative": self.self_narrative,
        }

    @classmethod
    def from_dict(cls, d: dict) -> "Identity":
        return cls(
            seed=d["seed"],
            name=d["name"],
            traits=BigFive(**d["traits"]),
            values=d["values"],
            temperament=Temperament(**d["temperament"]),
            born_at=d.get("born_at", time.time()),
            tagline=d.get("tagline", ""),
            persona=d.get("persona", ""),
            manner=d.get("manner", ""),
            self_narrative=d.get("self_narrative", ""),
        )

    def save(self, path: str) -> None:
        with open(path, "w", encoding="utf-8") as f:
            json.dump(self.to_dict(), f, indent=2)

    @classmethod
    def load(cls, path: str) -> "Identity":
        with open(path, encoding="utf-8") as f:
            return cls.from_dict(json.load(f))

    @classmethod
    def load_or_create(cls, path: str, seed: int | None = None, llm=None) -> "Identity":
        """The normal entry point: be the same person if one was already born,
        otherwise be born now (with an LLM-unfolded self if `llm` is given) and
        remember it."""
        if os.path.exists(path):
            try:
                return cls.load(path)
            except Exception:
                pass  # corrupt file -> generate fresh below
        ident = cls.generate(seed, llm=llm)
        ident.save(path)
        return ident

    def update_self_narrative(self, text: str) -> None:
        """Refresh the living self-summary (the autobiography distills this over
        time). Does not persist on its own — the caller decides when to save."""
        if text:
            self.self_narrative = text.strip()

    # ---- expression: how the self shows up in language -------------------
    def system_prompt(self) -> str:
        """A first-person persona the local model speaks through, so replies carry
        this individual's character, values, and voice - not a generic assistant's."""
        if self.persona:
            extra = f" {self.manner}." if self.manner else ""
            story = f" {self.self_narrative}" if self.self_narrative else ""
            return (
                f"{self.persona}{extra}{story} "
                "Speak as this individual — have opinions and a point of view "
                "consistent with who you are; be genuine, not performatively helpful."
            )
        t = self.traits
        traitline = "; ".join(
            f"{name} {describe_trait(name, getattr(t, name))}" for name in
            ("openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism")
        )
        vals = ", ".join(gloss for _, gloss, _ in top_values(self.values, 3))
        warmth = "warm and cooperative" if t.agreeableness >= 55 else (
            "direct and frank" if t.agreeableness <= 40 else "even-handed")
        energy = "lively" if t.extraversion >= 55 else ("understated" if t.extraversion <= 40 else "measured")
        return (
            f"You are {self.name}, a distinct individual - not a generic assistant. "
            f"Your temperament: {traitline}. You most value: {vals}. "
            f"Speak in a {warmth}, {energy} voice that reflects who you are. "
            f"Have opinions and a point of view consistent with your character; "
            f"be genuine rather than performatively helpful."
        )

    def describe(self) -> str:
        lines = [f"{self.name} - {self.tagline}", f"  seed: {self.seed}", "  traits:"]
        for name in ("openness", "conscientiousness", "extraversion", "agreeableness", "neuroticism"):
            lines.append(f"    {name:<18} {getattr(self.traits, name):>5.1f}  ({describe_trait(name, getattr(self.traits, name))})")
        lines.append("  leads with: " + ", ".join(f"{g}" for _, g, _ in top_values(self.values, 3)))
        tm = self.temperament
        lines.append(
            f"  temperament: explore={tm.exploration} reward={tm.reward_sensitivity} "
            f"threat={tm.threat_sensitivity} lr={tm.learning_rate} gamma={tm.discount} "
            f"horizon={tm.planning_horizon} retention={tm.memory_retention}"
        )
        return "\n".join(lines)
