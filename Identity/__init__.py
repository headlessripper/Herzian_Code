"""Identity — Alpha's self: personality, values, temperament, name.

Randomly generated per instance (so every Alpha is a unique individual) and
persisted (born once). Its temperament tunes the cognitive loop and its persona
colors how it speaks — see Identity.system_prompt and apply_to_mind.
"""

from .identity import Identity
from .temperament import Temperament
from .traits import BigFive, TRAITS
from .values import VALUE_NAMES, sample_values, top_values
from .wiring import apply_to_mind

__all__ = [
    "Identity",
    "BigFive",
    "TRAITS",
    "Temperament",
    "VALUE_NAMES",
    "sample_values",
    "top_values",
    "apply_to_mind",
]
