"""
LLMExtractor fills GraphMemory's `set_extractor` seam.

Phase 1 deliberately shipped no entity extraction ("no fake NLP"). This is the
real one: the local LLM reads text and returns the concepts and relations to
store in the knowledge graph. It turns raw language into graph structure the
step that lets Alpha `remember(text)` and have it become nodes and edges.
"""

from __future__ import annotations

from Core.config import setting

from .llm import LocalLLM

CONCEPT_MAX_TOKENS = setting("ALPHA_EXTRACT_CONCEPT_MAX_TOKENS", 128,
                             "Token budget for extracting concepts from a sentence.")
GRAPH_MAX_TOKENS = setting("ALPHA_EXTRACT_GRAPH_MAX_TOKENS", 256,
                           "Token budget for extracting a small knowledge graph from text.")

_CONCEPT_SYS = (
    "You extract the key entities and concepts from a sentence for a knowledge "
    "graph. Return a JSON array of short lowercase noun phrases (people, things, "
    "topics). No duplicates. 1 to 6 items."
)

_GRAPH_SYS = (
    "You extract a small knowledge graph from text. Return JSON of the form "
    '{"entities": ["..."], "relations": [["subject","relation","object"], ...]} '
    "using short lowercase phrases. Relations are verbs/verb-phrases. Keep it to "
    "the few clearest facts."
)


class LLMExtractor:
    def __init__(self, llm: LocalLLM):
        self.llm = llm

    def extract_concepts(self, text: str) -> list[str]:
        data = self.llm.json(f"Text: {text}", system=_CONCEPT_SYS, max_tokens=CONCEPT_MAX_TOKENS)
        if isinstance(data, list):
            return [str(x).strip().lower() for x in data if str(x).strip()]
        # Some models wrap it, e.g. {"concepts": [...]}
        if isinstance(data, dict):
            for v in data.values():
                if isinstance(v, list):
                    return [str(x).strip().lower() for x in v if str(x).strip()]
        return []

    def extract_graph(self, text: str) -> tuple[list[str], list[tuple[str, str, str]]]:
        data = self.llm.json(f"Text: {text}", system=_GRAPH_SYS, max_tokens=GRAPH_MAX_TOKENS)
        entities: list[str] = []
        relations: list[tuple[str, str, str]] = []
        if isinstance(data, dict):
            for e in data.get("entities", []) or []:
                if str(e).strip():
                    entities.append(str(e).strip().lower())
            for r in data.get("relations", []) or []:
                if isinstance(r, (list, tuple)) and len(r) == 3:
                    s, rel, o = (str(x).strip().lower() for x in r)
                    if s and rel and o:
                        relations.append((s, rel, o))
        return entities, relations

    # ---- wiring helpers ---------------------------------------------------
    def attach_to(self, memory) -> None:
        """Install concept extraction so memory.remember(text) auto-populates
        the graph with mentioned concepts."""
        memory.set_extractor(self.extract_concepts)

    def remember_text(self, memory, text: str) -> int:
        """Full ingest: extract a small graph, write its relations as edges, and
        store the raw text as an observation linked to all mentioned concepts."""
        entities, relations = self.extract_graph(text)
        for s, rel, o in relations:
            memory.relate(s, rel, o)
            if s not in entities:
                entities.append(s)
            if o not in entities:
                entities.append(o)
        mentions = entities or self.extract_concepts(text)
        return memory.remember(text, mentions=mentions)
