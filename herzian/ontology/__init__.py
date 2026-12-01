"""Herzian's ontology (spec §3.6): typed entities and checked relations beside GraphMemory.

    schema.py  upper, software and operational types; relations with domain, range, transitivity
    store.py   the typed graph (SQLite): add, relate, find, closure, contradictions, describe
    code.py    deterministic indexing of Python code into it
    query.py   the `knowledge` tool the model pulls from
"""
from .schema import RELATIONS, TYPES, check, is_a
from .store import Ent, Ontology, OntologyError

__all__ = ["Ent", "Ontology", "OntologyError", "RELATIONS", "TYPES", "check", "is_a"]
