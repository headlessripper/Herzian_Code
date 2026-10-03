"""Practice (Phase 15-P): a second, small model plays people who talk with the
full mind, in a fork, for weeks of simulated time, so the organs that learn
from experience get experience. See docs/superpowers/specs/*15p*."""
from .partner import Partner
from .personas import Persona, load_personas
from .run import practice

__all__ = ["Partner", "Persona", "load_personas", "practice"]
