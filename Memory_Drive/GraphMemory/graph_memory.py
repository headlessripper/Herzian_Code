"""
GraphMemory: an associative, self-strengthening knowledge-graph memory.

This is Phase 1 of the Alpha build. It is intentionally standalone and has no
dependency on Alpha.py it is developed and tested in isolation, then hooked
into Alpha's Brain later.

What it is, in brain terms:
  * Nodes (entities/concepts) linked by weighted, typed edges (synapses).
  * Storage on disk (SQLite) is long-term memory; a networkx graph in RAM is the
    active working copy used for fast association.
  * Recall works by cue -> vector match on a few nodes -> spreading activation
    across strong edges -> the most-activated concepts and their raw memories.
  * Hebbian learning: concepts recalled together get their connecting synapse
    strengthened. Decay slowly weakens unused synapses (forgetting/pruning).

What it deliberately does NOT do yet:
  * It does not parse free text into entities/relations by itself. That step is
    a clean seam (`extractor`) meant to be filled by Alpha's LLM later. For now
    you provide structure explicitly, which keeps this layer testable and honest.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field

import networkx as nx
import numpy as np
from Core import clock

log = logging.getLogger("alpha.memory")

from Core.config import setting

from .activation import BRIDGE_DECAY, HOP_DECAY, HOPS, spread_activation

CONTEXT_CONCEPTS = setting("ALPHA_GRAPH_CONTEXT_CONCEPTS", 8, "Concepts listed in a recall's prompt context.")
CONTEXT_OBSERVATIONS = setting("ALPHA_GRAPH_CONTEXT_OBSERVATIONS", 6,
                               "Memories listed in a recall's prompt context.")
RECALL_SEEDS = setting("ALPHA_GRAPH_RECALL_SEEDS", 5, "Concepts nearest the cue that seed activation.")
RECALL_MAX_CONCEPTS = setting("ALPHA_GRAPH_RECALL_MAX_CONCEPTS", 12, "Concepts a recall returns.")
RECALL_FAN_OUT = setting("ALPHA_GRAPH_RECALL_FAN_OUT", 5,
                         "Children a category may pass activation to (bounds hub blow-up).")
CO_OCCUR_WEIGHT = setting("ALPHA_GRAPH_CO_OCCUR_WEIGHT", 1.0,
                          "Link strength added between concepts mentioned together.")
CO_RECALL_WEIGHT = setting("ALPHA_GRAPH_CO_RECALL_WEIGHT", 0.25,
                           "Link strength added between concepts recalled together (Hebbian).")
RECALL_BOOST = setting("ALPHA_GRAPH_RECALL_BOOST", 0.5, "Strength a memory gains each time it is recalled.")
SIMILAR_OBSERVATION = setting("ALPHA_GRAPH_SIMILAR_OBSERVATION", 0.9,
                              "Cosine similarity at which two memories count as the same.")
WEAKEN_FACTOR = setting("ALPHA_GRAPH_WEAKEN_FACTOR", 0.5, "Multiplier when a link is weakened.")
LINK_FLOOR = setting("ALPHA_GRAPH_LINK_FLOOR", 0.05, "Links weaker than this are removed.")
DECAY_FACTOR = setting("ALPHA_GRAPH_DECAY_FACTOR", 0.95, "Default per-decay link multiplier.")
MERGE_SIMILARITY = setting("ALPHA_GRAPH_MERGE_SIMILARITY", 0.92,
                           "Cosine similarity at which two concepts are merged as duplicates.")
MERGE_MAX = setting("ALPHA_GRAPH_MERGE_MAX", 200, "Most concept merges per sleep.")
CLUSTER_SIMILARITY = setting("ALPHA_GRAPH_CLUSTER_SIMILARITY", 0.55,
                             "Cosine similarity for concepts to share a category parent.")
CLUSTER_MIN_SIZE = setting("ALPHA_GRAPH_CLUSTER_MIN_SIZE", 2, "Concepts needed to form a category.")
MAX_NEW_PARENTS = setting("ALPHA_GRAPH_MAX_NEW_PARENTS", 20, "Most new categories per sleep.")
SEED_SIMILAR_K = setting("ALPHA_WS_SEED_SIMILAR_K", 3, "Similar existing concepts linked to each new concept.")
SEED_SIMILAR_FLOOR = setting("ALPHA_WS_SEED_SIMILAR_FLOOR", 0.5,
                             "Cosine similarity needed to link a new concept to an existing one.")
RECALL_VECTOR_K = setting("ALPHA_GRAPH_RECALL_VECTOR_K", 8,
                          "Memories found directly by meaning (not via concepts) added to a recall's candidates.")
RECALL_MAX_OBS = setting("ALPHA_GRAPH_RECALL_MAX_OBS", 20, "Most memories a recall returns, best first.")
RECALL_BOOST_TOP = setting("ALPHA_GRAPH_RECALL_BOOST_TOP", 5,
                           "Only the best this many recalled memories are strengthened by being recalled.")
READ_WEIGHT = setting("ALPHA_GRAPH_READ_WEIGHT", 0.85,
                      "Ranking weight of a fact read in a book versus a lived memory (1.0).")
ASSOC_WEIGHT = setting("ALPHA_GRAPH_ASSOC_WEIGHT", 0.3,
                       "How much a memory's concepts being active (association) adds to its match with the cue.")
RECALL_NODE_TYPES = ("concept", "category")
STALE_WEIGHT = setting("ALPHA_GRAPH_STALE_WEIGHT", 0.4,
                       "Ranking weight of a memory whose fact has since changed.")
FAN_REF = setting("ALPHA_GRAPH_FAN_REF", 10, "Links a concept may have before the fan effect damps it.")
from .embeddings import Embedder, cosine, get_default_embedder
from .storage import Storage

READ_PREFIX = "(read in "                 # before Phase 15-A the source lived in the text
DREAM_PREFIX = "A daydream of mine: "
SOURCES = ("lived", "read", "web", "dream", "general", "self")
LEARNED = frozenset({"read", "web"})        # facts learned from text, not lived
SESSION_GAP_S = setting("ALPHA_SESSION_GAP_S", 1800.0,
                        "Seconds without a turn after which a new conversation (session) begins.")
# Words that are not concepts: function words and book furniture.
JUNK_CONCEPTS = frozenset("""
a an the and or but if then than that this these those there here into onto from with without
about above below more most less least some any many much very just also only even still
dont don't doesnt didnt cant can't wont isnt im i'm ive youre its it's thing things stuff
give get got make made take took put say said tell told know want need like use used
isbn font page pages chapter edition publisher copyright license licence preface contents
index appendix figure table section online highlighting attribution
""".split())


def is_read(text: str) -> bool:
    """A memory text still carrying the pre-15-A '(read in ...)' prefix."""
    return (text or "").startswith(READ_PREFIX)


def parse_legacy(text: str) -> tuple[str, str, str]:
    """(clean text, source, origin) for a memory stored before Phase 15-A."""
    t = text or ""
    if t.startswith(READ_PREFIX):
        close = t.find(") ")
        if close != -1:
            title, body = t[len(READ_PREFIX):close], t[close + 2:]
            if title.startswith("Wikipedia: "):
                return body, "web", title[len("Wikipedia: "):]
            return body, "read", title
    if t.startswith(DREAM_PREFIX):
        return t[len(DREAM_PREFIX):], "dream", ""
    return t, "lived", ""


def valid_concept(name: str) -> bool:
    n = (name or "").strip().lower()
    return len(n) >= 3 and n not in JUNK_CONCEPTS and not n.replace(" ", "").isdigit()


def _normalize_name(name: str) -> str:
    """Normalize concept names to canonical forms for duplicate detection.

    Removes plural forms and case for comparison: 'cars' -> 'car', 'Car' -> 'car'.
    """
    n = name.strip().lower()
    if len(n) > 3 and n.endswith("es"):
        return n[:-2]
    if len(n) > 3 and n.endswith("s"):
        return n[:-1]
    return n


@dataclass
class RecalledConcept:
    entity_id: int
    name: str
    type: str
    activation: float
    similarity: float  # direct cue similarity (0 if reached only by spreading)
    bridged: bool = False  # True if reached via is_a edges (not a direct seed)


@dataclass
class RecallResult:
    query: str
    concepts: list[RecalledConcept] = field(default_factory=list)
    observations: list[str] = field(default_factory=list)
    similarities: list[float] = field(default_factory=list)   # each observation's own match to the cue
    scores: list[float] = field(default_factory=list)         # match plus association: the ranking

    def as_context(self, max_concepts: int = CONTEXT_CONCEPTS,
                   max_observations: int = CONTEXT_OBSERVATIONS) -> str:
        """Render recall into a compact text block suitable for an LLM prompt."""
        lines: list[str] = []
        if self.concepts:
            top = ", ".join(c.name for c in self.concepts[:max_concepts])
            lines.append(f"Related concepts: {top}")
        if self.observations:
            lines.append("Relevant memories:")
            for obs in self.observations[:max_observations]:
                lines.append(f"  - {obs}")
        return "\n".join(lines)


class GraphMemory:
    def __init__(
        self,
        path: str = "graph_memory.sqlite",
        embedder: Embedder | None = None,
    ):
        self.storage = Storage(path)
        self.embedder = embedder or get_default_embedder()
        # MultiDiGraph, not DiGraph: two nodes can be joined by several edges of
        # different relation types (e.g. "check" and "co_occurs"). A plain
        # DiGraph would collapse them into one and silently lose relations.
        self.graph = nx.MultiDiGraph()
        try:
            self._reconcile_embedding_space()
        except Exception as e:
            log.error("embedding-space check failed: %s", e)
        self._load_graph()
        try:
            self._backfill_provenance()
        except Exception as e:
            log.error("provenance backfill failed: %s", e)

    def embedder_id(self) -> str:
        """Which model made the vectors: its class, model name and width. Two models of the same width
        produce incomparable vectors too, so the width alone does not identify the space."""
        dim = int(getattr(self.embedder, "dim", 0) or self.embedder.embed("probe").size)
        name = getattr(self.embedder, "model_name", "") or ""
        return f"{type(self.embedder).__name__}:{name}:{dim}"

    def _reconcile_embedding_space(self) -> int:
        """Every stored vector must live in the current embedder's space. When
        the embedder changed (the semantic model failed to load and the hashing
        fallback took over, or a new model was installed), vectors from another
        model would make recall compare incomparable things or fail outright.
        Re-embed those rows from their text with the current embedder, loudly:
        every row when the recorded embedder differs, else rows of another width.
        Returns how many rows were re-embedded."""
        try:
            dim = int(getattr(self.embedder, "dim", 0) or self.embedder.embed("probe").size)
            ident = self.embedder_id()
        except Exception:
            return 0
        conn = self.storage.conn
        recorded = self.storage.get_meta("embedder")
        if recorded and recorded != ident:
            obs = conn.execute("SELECT id, content FROM observations WHERE embedding IS NOT NULL").fetchall()
            ents = conn.execute("SELECT id, name FROM entities WHERE embedding IS NOT NULL").fetchall()
            why = f"made by {recorded}"
        else:
            width = dim * 4                              # float32 blobs
            obs = conn.execute("SELECT id, content FROM observations WHERE embedding IS NOT NULL "
                               "AND length(embedding) != ?", (width,)).fetchall()
            ents = conn.execute("SELECT id, name FROM entities WHERE embedding IS NOT NULL "
                                "AND length(embedding) != ?", (width,)).fetchall()
            why = f"of another width than {dim}"
        if obs or ents:
            log.error("memory vectors %s; re-embedding %d memories and %d concepts with %s",
                      why, len(obs), len(ents), ident)
            from .storage import _to_blob
            for oid, text in obs:
                conn.execute("UPDATE observations SET embedding=? WHERE id=?",
                             (_to_blob(self.embedder.embed(text or "")), int(oid)))
            for eid, name in ents:
                conn.execute("UPDATE entities SET embedding=? WHERE id=?",
                             (_to_blob(self.embedder.embed(name or "")), int(eid)))
            conn.commit()
        if recorded != ident:
            self.storage.set_meta("embedder", ident)
        return len(obs) + len(ents)

    def _backfill_provenance(self) -> int:
        """Phase 15-A, idempotent: memories stored with a source prefix get the
        prefix moved into columns (and are re-embedded without it); lived
        memories without a conversation get one, split where silence was longer
        than SESSION_GAP_S, and are marked as with the user."""
        conn = self.storage.conn
        fixed = 0
        rows = conn.execute("SELECT id, content FROM observations WHERE content LIKE ? OR content LIKE ?",
                            (READ_PREFIX + "%", DREAM_PREFIX + "%")).fetchall()
        for oid, text in rows:
            body, source, origin = parse_legacy(text)
            if source == "lived":
                continue
            try:
                emb = self.embedder.embed(body)
            except Exception:
                emb = None
            self.storage.set_provenance(int(oid), content=body, embedding=emb, source=source, origin=origin)
            fixed += 1
        lived = conn.execute("SELECT id, created FROM observations WHERE (source='lived' OR source IS NULL) "
                             "AND (session='' OR session IS NULL) ORDER BY created").fetchall()
        session, last = None, None
        for oid, created in lived:
            if session is None or created - last > SESSION_GAP_S:
                session = f"s{int(created)}"
            last = created
            self.storage.set_provenance(int(oid), source="lived", person="user", session=session)
            fixed += 1
        if fixed:
            conn.commit()
            self._vec_cache = None
        return fixed

    # ---- load / sync ------------------------------------------------------
    def _load_graph(self) -> None:
        """Rebuild the in-memory working graph from durable storage."""
        self.graph.clear()
        for node in self.storage.all_entities():
            self.graph.add_node(
                node.id, name=node.name, type=node.type, embedding=node.embedding
            )
        for edge in self.storage.all_edges():
            # key=relation type so parallel relations stay distinct and repeated
            # upserts of the same relation update the same edge.
            self.graph.add_edge(
                edge.src,
                edge.dst,
                key=edge.type,
                type=edge.type,
                weight=edge.weight,
                id=edge.id,
            )

    def forget_concept(self, entity_id: int) -> int:
        """Erase a concept and the memories only about it, from storage and the working graph."""
        n = self.storage.forget_entity(int(entity_id))
        if self.graph.has_node(int(entity_id)):
            self.graph.remove_node(int(entity_id))
        self._vec_cache = None
        return n

    # ---- writing memory ---------------------------------------------------
    def add_concept(self, name: str, type: str = "concept") -> int:
        """Add or refresh a single concept node (embedded by its name)."""
        emb = self.embedder.embed(name)
        eid = self.storage.upsert_entity(name, type, emb)
        self.graph.add_node(eid, name=name, type=type, embedding=emb)
        return eid

    def relate(
        self,
        src_name: str,
        relation: str,
        dst_name: str,
        src_type: str = "concept",
        dst_type: str = "concept",
        weight_delta: float = 1.0,
    ) -> None:
        """Assert a relationship, strengthening the synapse if it already exists.

        e.g. relate("Nate", "building", "Alpha")
        """
        src = self.add_concept(src_name, src_type)
        dst = self.add_concept(dst_name, dst_type)
        edge_id = self.storage.upsert_edge(src, dst, relation, weight_delta)
        # keep working graph in sync with new weight
        weight = self._edge_weight(src, dst, relation) or weight_delta
        self.graph.add_edge(
            src, dst, key=relation, type=relation, weight=weight, id=edge_id
        )

    def remember(
        self,
        text: str,
        mentions: list[str] | None = None,
        mention_type: str = "concept",
        valence: float | None = None,
        arousal: float | None = None,
        source: str = "lived",
        origin: str = "",
        person: str = "",
        session: str = "",
    ) -> int:
        """Store a raw memory (observation) and link it to the concepts it mentions.

        `mentions` is the list of concept names this memory is about. Providing it
        explicitly is the honest stand-in for LLM entity extraction, which Alpha
        will supply later via `set_extractor`.
        """
        entity_ids: list[int] = []
        names = mentions if mentions is not None else self._extract(text)
        for name in names:
            if valid_concept(name):
                entity_ids.append(self.add_concept(name, mention_type))
        # Co-mentioned concepts fire together -> wire together.
        self._reinforce_group(entity_ids, relation="co_occurs", weight_delta=CO_OCCUR_WEIGHT)
        existing = self.storage.observation_id_by_content(text, source=source, origin=origin, person=person)
        if existing is not None:                 # the same memory from the same place and person: no duplicate row
            self.storage.link_mentions(existing, entity_ids)
            return existing
        emb = self.embedder.embed(text)
        return self.storage.add_observation(text, emb, entity_ids, valence=valence, arousal=arousal,
                                            source=source, origin=origin, person=person, session=session)

    def seed_similar(self, concepts: list[str], k: int = SEED_SIMILAR_K,
                     floor: float = SEED_SIMILAR_FLOOR) -> None:
        """For each concept, relate it to its top-k most cosine-similar existing
        graph nodes (>= floor). Fail-soft per concept: one bad embed never stops
        the rest."""
        if not concepts:
            return
        for c in concepts:
            if not valid_concept(c):
                continue
            try:
                cv = self.embedder.embed(c); cn = np.linalg.norm(cv)
                if cn == 0:
                    continue
                sims = []
                for nid, data in self.graph.nodes(data=True):
                    nm = data.get("name"); ev = data.get("embedding")
                    if not nm or nm == c or ev is None:
                        continue
                    if ev.size != cv.size:
                        continue                 # another embedding space: incomparable
                    en = np.linalg.norm(ev)
                    if en:
                        sims.append((nm, float(np.dot(cv, ev) / (cn * en))))
                for nm, s in sorted(sims, key=lambda x: x[1], reverse=True)[:k]:
                    if s >= floor:
                        self.relate(c, "similar_to", nm, weight_delta=s)
            except Exception:
                continue

    # ---- extractor seam (LLM plugs in here later) -------------------------
    def set_extractor(self, extractor) -> None:
        """Install a callable text -> list[str] of concept names.

        Alpha's LLM will provide a real one. Default extraction is empty on
        purpose (no fake NLP)."""
        self._extractor = extractor

    def _extract(self, text: str) -> list[str]:
        extractor = getattr(self, "_extractor", None)
        if extractor is None:
            return []
        return list(extractor(text))

    # ---- recall -----------------------------------------------------------
    def recall(
        self,
        query: str,
        top_k_seeds: int = RECALL_SEEDS,
        hops: int = HOPS,
        hop_decay: float = HOP_DECAY,
        max_concepts: int = RECALL_MAX_CONCEPTS,
        reinforce: bool = True,
        bridge_decay: float = BRIDGE_DECAY,
        fan_out_cap: int | None = RECALL_FAN_OUT,
        min_sim: float = 0.0,
    ) -> RecallResult:
        """Associative recall: cue -> vector seeds -> spreading activation ->
        the memories attached to the activated concepts, plus the memories
        nearest the cue by meaning, ranked by how well each matches the cue
        (a read fact counts for READ_WEIGHT of a lived one) and dropped below
        `min_sim`, so a recall can honestly come back empty."""
        q = self.embedder.embed(query)

        # 1. Sensory match: nearest concepts to the cue.
        sims: list[tuple[int, float]] = []
        for node_id, data in self.graph.nodes(data=True):
            emb = data.get("embedding")
            if emb is None or data.get("type", "concept") not in RECALL_NODE_TYPES:
                continue                     # habits and other non-concepts are not recall seeds
            sims.append((node_id, cosine(q, emb)))
        sims.sort(key=lambda x: x[1], reverse=True)
        seeds_list = [(nid, s) for nid, s in sims[:top_k_seeds] if s > 0.0]
        seeds = {nid: s for nid, s in seeds_list}
        similarity_by_node = dict(seeds)

        if not seeds:                      # no concept fits: memories can still match by meaning
            ranked_obs = self._rank_observations(q, [], min_sim)
            return RecallResult(query=query, observations=[r[1] for r in ranked_obs],
                                similarities=[r[3] for r in ranked_obs], scores=[r[2] for r in ranked_obs])

        # 2. Spreading activation across synapses.
        activation, bridged_ids = spread_activation(
            self.graph, seeds, hops=hops, hop_decay=hop_decay,
            bridge_decay=bridge_decay, fan_out_cap=fan_out_cap, track_bridged=True,
            fan_ref=FAN_REF,
        )

        # 3. Hebbian: the seed concepts co-activated by this cue wire together.
        if reinforce and len(seeds) > 1:
            self._reinforce_group(
                list(seeds.keys()), relation="co_recalled", weight_delta=CO_RECALL_WEIGHT
            )

        # 4. Rank concepts by activation.
        ranked = sorted(activation.items(), key=lambda x: x[1], reverse=True)
        concepts: list[RecalledConcept] = []
        for nid, act in ranked[:max_concepts]:
            if nid not in self.graph:
                continue
            data = self.graph.nodes[nid]
            # A node is bridged only if it is in bridged_ids AND not a direct seed.
            is_bridged = (nid in bridged_ids) and (nid not in seeds)
            concepts.append(
                RecalledConcept(
                    entity_id=nid,
                    name=data.get("name", str(nid)),
                    type=data.get("type", "concept"),
                    activation=float(act),
                    similarity=float(similarity_by_node.get(nid, 0.0)),
                    bridged=is_bridged,
                )
            )

        # 5. Pull raw memories attached to the most-activated concepts.
        top_entity_ids = [c.entity_id for c in concepts]
        obs = self.storage.observations_for_entities(top_entity_ids)
        acts = {c.entity_id: c.activation for c in concepts}
        ranked_obs = self._rank_observations(q, obs, min_sim, acts)
        try:
            self.storage.touch_observations([r[0] for r in ranked_obs[:RECALL_BOOST_TOP]],
                                            now=clock.now(), boost=RECALL_BOOST)
        except Exception as e:
            log.debug("recall boost skipped: %s", e)
        return RecallResult(query=query, concepts=concepts,
                            observations=[r[1] for r in ranked_obs],
                            similarities=[r[3] for r in ranked_obs], scores=[r[2] for r in ranked_obs])

    def _rank_observations(self, q, obs, min_sim: float, acts: dict | None = None) -> list[tuple]:
        """(id, text, score, similarity), best first: the concept-attached memories plus the
        nearest by meaning. score = similarity to the cue + ASSOC_WEIGHT x how
        active its most active concept is (relative to the most active one):
        a memory comes up because it matches, because it is associated, or both.
        A fact learned from text (source read/web) counts READ_WEIGHT; below
        `min_sim` it is dropped."""
        qv = np.asarray(q, dtype=np.float32).ravel()
        qn = float(np.linalg.norm(qv)) or 1.0
        cands: dict[int, tuple[str, float]] = {}
        for o in obs:
            e = None if o.embedding is None else np.asarray(o.embedding, dtype=np.float32).ravel()
            if e is None or e.size != qv.size:
                s = 0.0
            else:
                s = float(np.dot(qv, e) / (qn * (float(np.linalg.norm(e)) or 1.0)))
            cands[o.id] = (o.content, s)
        try:
            for oid, text, s in self.recall_by_vector(qv, RECALL_VECTOR_K, min_sim):
                cands.setdefault(oid, (text, s))
        except Exception as e:
            log.debug("vector recall skipped: %s", e)
        try:
            sources = self.storage.sources_of(list(cands))
        except Exception:
            sources = {}
        support: dict[int, float] = {}
        if acts:
            top = max(acts.values()) or 1.0
            try:
                for oid, eids in self.storage.mentions_of(list(cands)).items():
                    support[oid] = max((acts.get(e, 0.0) for e in eids), default=0.0) / top
            except Exception as e:
                log.debug("association support skipped: %s", e)
        scored = []
        for oid, (t, s) in cands.items():
            src, stale = sources.get(oid, ("lived", False))
            learned = src in LEARNED or is_read(t)
            score = (s + ASSOC_WEIGHT * support.get(oid, 0.0)) * (READ_WEIGHT if learned else 1.0)
            if stale:                                  # since changed: the old value must not outvote the new
                score *= STALE_WEIGHT
            if score >= min_sim:
                scored.append((oid, t, score, s))
        scored.sort(key=lambda r: r[2], reverse=True)
        return scored[:RECALL_MAX_OBS]

    def recall_by_vector(self, vec, k: int = 3, min_sim: float = 0.0) -> list[tuple[int, str, float]]:
        """The observations whose stored embedding is closest to a vector, as
        (id, text, cosine similarity), best first, at least `min_sim` (Phase 13).
        This is how a prediction becomes a query: the cortex predicts where
        things are going and the hippocampus completes it with a stored episode.
        A normalized matrix of every observation is cached and rebuilt when the
        observations change; numpy over a few thousand rows is far below a
        millisecond, and an index can go behind this same call later."""
        v = np.asarray(vec, dtype=np.float32).ravel()
        n = float(np.linalg.norm(v)) if v.size else 0.0
        if n == 0.0 or not np.all(np.isfinite(v)):
            return []
        row = self.storage.conn.execute("SELECT COUNT(*), COALESCE(MAX(id), 0) FROM observations").fetchone()
        key = (int(row[0]), int(row[1]))
        cache = getattr(self, "_vec_cache", None)
        if cache is None or cache[0] != key:
            rows = [(o.id, o.content, o.embedding) for o in self.storage.all_observations()
                    if o.embedding is not None and np.asarray(o.embedding).size == v.size]
            if rows:
                M = np.stack([np.asarray(r[2], dtype=np.float32).ravel() for r in rows])
                M /= np.maximum(np.linalg.norm(M, axis=1, keepdims=True), 1e-12)
            else:
                M = None
            cache = self._vec_cache = (key, [r[0] for r in rows], [r[1] for r in rows], M)
        _, ids, texts, M = cache
        if M is None or M.shape[1] != v.size:
            return []
        sims = M @ (v / n)
        order = np.argsort(-sims)[: max(0, int(k))]
        return [(ids[i], texts[i], float(sims[i])) for i in order if sims[i] >= min_sim]

    def find_similar_observation(self, text: str, threshold: float = SIMILAR_OBSERVATION):
        """Return (id, content) of the stored observation most similar to `text` above
        `threshold` (cosine of the embedder's vectors), or None. Used for reconsolidation."""
        try:
            q = self.embedder.embed(text)
            qn = np.linalg.norm(q)
            if qn == 0:
                return None
            best = None
            best_sim = 0.0
            for o in self.storage.all_observations():
                if o.embedding is None or o.embedding.size != q.size:
                    continue
                on = np.linalg.norm(o.embedding)
                if on == 0:
                    continue
                sim = float(np.dot(q, o.embedding) / (qn * on))
                if sim > best_sim:
                    best_sim = sim
                    best = o
            if best is not None and best_sim >= threshold:
                return (best.id, best.content)
        except Exception:
            pass
        return None

    def edge_strength(
        self,
        src_name: str,
        dst_name: str,
        relation: str,
        src_type: str = "concept",
        dst_type: str = "concept",
    ) -> float:
        """Weight of the src --relation--> dst synapse by name, or 0.0 if absent.

        Both src and dst default to "concept" type, but can be narrowed or widened
        via src_type and dst_type parameters (e.g. dst_type="category" for is_a edges).
        """
        try:
            src = self.storage.find_entity(src_name, src_type)
            dst = self.storage.find_entity(dst_name, dst_type)
            if src is None or dst is None:
                return 0.0
            w = self.storage.get_edge_weight(src, dst, relation)
            return float(w) if w is not None else 0.0
        except Exception:
            return 0.0

    # ---- generic graph queries -------------------------------------------
    def _node_id_by_name(self, name: str, type: str = "concept") -> int | None:
        return self.storage.find_entity(name, type)

    def neighbors(
        self, name: str, relation: str | None = None, type: str = "concept"
    ) -> list[tuple[str, float, str]]:
        """Outgoing neighbors of a concept as (name, weight, relation),
        strongest first. Optionally filtered to a single relation type."""
        nid = self._node_id_by_name(name, type)
        if nid is None or nid not in self.graph:
            return []
        out: list[tuple[str, float, str]] = []
        for _, dst, data in self.graph.out_edges(nid, data=True):
            rel = data.get("type", "related_to")
            if relation is not None and rel != relation:
                continue
            out.append(
                (self.graph.nodes[dst].get("name", str(dst)), float(data.get("weight", 0.0)), rel)
            )
        out.sort(key=lambda x: x[1], reverse=True)
        return out

    def total_outgoing_weight(self, name: str, relation: str | None = None) -> float:
        return sum(w for _, w, _ in self.neighbors(name, relation))

    # ---- learning / maintenance ------------------------------------------
    def _reinforce_group(
        self, entity_ids: list[int], relation: str, weight_delta: float
    ) -> None:
        """Strengthen pairwise synapses among a set of co-active concepts."""
        unique = list(dict.fromkeys(entity_ids))
        for i in range(len(unique)):
            for j in range(i + 1, len(unique)):
                a, b = unique[i], unique[j]
                edge_id = self.storage.upsert_edge(a, b, relation, weight_delta)
                w = self._edge_weight(a, b, relation) or weight_delta
                self.graph.add_edge(
                    a, b, key=relation, type=relation, weight=w, id=edge_id
                )

    def weaken(
        self,
        src_name: str,
        relation: str,
        dst_name: str,
        factor: float = WEAKEN_FACTOR,
        floor: float = LINK_FLOOR,
        type: str = "concept",
    ) -> None:
        """Weaken one specific association (extinction). Used when a prediction
        turned out wrong: the mistaken synapse fades so the model can relearn."""
        src = self._node_id_by_name(src_name, type)
        dst = self._node_id_by_name(dst_name, type)
        if src is None or dst is None:
            return
        self.storage.scale_edge(src, dst, relation, factor, floor)
        new_w = self.storage.get_edge_weight(src, dst, relation)
        if new_w is None:
            if self.graph.has_edge(src, dst, key=relation):
                self.graph.remove_edge(src, dst, key=relation)
        else:
            self.graph.add_edge(
                src, dst, key=relation, type=relation, weight=new_w
            )

    def decay(self, factor: float = DECAY_FACTOR, floor: float = LINK_FLOOR) -> int:
        """Forgetting pass: weaken all synapses; prune the ones that fade out.

        Returns the number of pruned edges. Call this on a slow timer (e.g. daily)
        instead of the old brute-force 24h wipe."""
        pruned = self.storage.decay_edges(factor, floor)
        self._load_graph()  # resync working graph after structural change
        return pruned

    def merge_duplicate_concepts(self, sim_threshold: float = MERGE_SIMILARITY,
                                 max_merges: int = MERGE_MAX) -> int:
        """Collapse near-duplicate concept nodes (normalized-string OR cosine>=
        sim_threshold) into a canonical node. Returns count merged. Fail-soft."""
        try:
            import numpy as np
            rows = self.storage.concepts_with_embeddings()
            if len(rows) < 2:
                return 0
            degree = {nid: (self.graph.degree(nid) if nid in self.graph else 0)
                      for nid, _, _ in rows}

            def canonical(a, b):  # keep higher degree, tie-break lower id
                (ia, ib) = (a, b)
                if degree.get(ib, 0) > degree.get(ia, 0):
                    ia, ib = ib, ia
                elif degree.get(ia, 0) == degree.get(ib, 0) and ib < ia:
                    ia, ib = ib, ia
                return ia, ib

            norms = {nid: (float(np.linalg.norm(e)) or 1.0) for nid, _, e in rows}
            emb = {nid: e for nid, _, e in rows}
            gone: set[int] = set()
            merges: list[tuple[int, int]] = []
            # 1) string duplicates
            by_norm: dict[str, int] = {}
            for nid, name, _ in rows:
                key = _normalize_name(name)
                if key in by_norm:
                    keep, drop = canonical(by_norm[key], nid)
                    if drop not in gone:
                        merges.append((keep, drop)); gone.add(drop)
                        by_norm[key] = keep
                else:
                    by_norm[key] = nid
            # 2) cosine duplicates among survivors
            live = [(nid, name) for nid, name, _ in rows if nid not in gone]
            for i in range(len(live)):
                a = live[i][0]
                if a in gone:
                    continue
                for j in range(i + 1, len(live)):
                    b = live[j][0]
                    if b in gone:
                        continue
                    sim = float(np.dot(emb[a], emb[b]) / (norms[a] * norms[b]))
                    if sim >= sim_threshold:
                        keep, drop = canonical(a, b)
                        merges.append((keep, drop)); gone.add(drop)
            applied = 0
            try:
                for keep, drop in merges:
                    if applied >= max_merges:
                        break
                    self.storage.merge_entities(keep, drop)
                    applied += 1
            except Exception as e:
                log.error("merge failed after %d applied: %s", applied, e)
            finally:
                if applied > 0:
                    self._load_graph()      # resync working graph after mutation
            return applied
        except Exception as e:
            log.error("merge_duplicate_concepts failed: %s", e)
            return 0

    def build_hierarchy(self, namer, *, cluster_threshold: float = CLUSTER_SIMILARITY,
                        min_cluster_size: int = CLUSTER_MIN_SIZE,
                        max_new_parents: int = MAX_NEW_PARENTS) -> int:
        """Cluster concept nodes and give each new cluster a named category parent
        (children linked via is_a). Reuses an existing category whose centroid is
        close enough. Returns parents created. Fail-soft."""
        try:
            rows = self.storage.concepts_with_embeddings()
            if len(rows) < min_cluster_size:
                return 0
            ids = [nid for nid, _, _ in rows]
            names = {nid: nm for nid, nm, _ in rows}
            vecs = {nid: e for nid, _, e in rows}
            norms = {nid: (float(np.linalg.norm(e)) or 1.0) for nid, e in vecs.items()}

            def cos(a, b):
                return float(np.dot(vecs[a], vecs[b]) / (norms[a] * norms[b]))

            sim_g = nx.Graph()
            sim_g.add_nodes_from(ids)
            for i in range(len(ids)):
                for j in range(i + 1, len(ids)):
                    if cos(ids[i], ids[j]) >= cluster_threshold:
                        sim_g.add_edge(ids[i], ids[j])

            # existing category centroids for reuse
            cats = [(n.id, n.name, n.embedding)
                    for n in self.storage.all_entities()
                    if n.type == "category" and n.embedding is not None]

            created = 0
            centroids_to_store: list[tuple[str, np.ndarray]] = []
            for comp in nx.connected_components(sim_g):
                comp = [c for c in comp if c in vecs]
                if len(comp) < min_cluster_size:
                    continue
                centroid = np.mean([vecs[c] for c in comp], axis=0)
                cn = float(np.linalg.norm(centroid)) or 1.0
                # reuse an existing category if its centroid is close enough
                reused = None
                for _, cname, cemb in cats:
                    en = float(np.linalg.norm(cemb)) or 1.0
                    if float(np.dot(centroid, cemb) / (cn * en)) >= cluster_threshold:
                        reused = cname
                        break
                is_new = False
                if reused is None:
                    if created >= max_new_parents:
                        continue
                    label = (namer([names[c] for c in comp]) or "").strip()
                    if not label:
                        continue
                    reused = label
                    # The cortex may name two clusters alike; one parent per name.
                    if not any(cname == label for _, cname, _ in cats):
                        created += 1
                        is_new = True
                        # Visible to later clusters in this same pass, so two
                        # clusters needing the same new parent share it.
                        cats.append((None, label, centroid))
                for c in comp:
                    sim = float(np.dot(vecs[c], centroid) / (norms[c] * cn))
                    self.relate(names[c], "is_a", reused,
                                dst_type="category", weight_delta=max(0.1, sim))
                # After relates, store the cluster centroid for future reuse
                if is_new:
                    centroids_to_store.append((reused, centroid))

            # Now overwrite centroids with the true cluster embeddings
            for label, centroid in centroids_to_store:
                self.storage.upsert_entity(label, "category", embedding=centroid)

            if created:
                self._load_graph()
            return created
        except Exception as e:
            log.error("build_hierarchy failed: %s", e)
            return 0

    # ---- helpers ----------------------------------------------------------
    def _edge_weight(self, src: int, dst: int, relation: str) -> float | None:
        return self.storage.get_edge_weight(src, dst, relation)

    def stats(self) -> dict[str, int]:
        return self.storage.counts()

    def close(self) -> None:
        self.storage.close()

    def checkpoint(self) -> None:
        """Persist pending WAL writes to the main file (see Storage.checkpoint)."""
        self.storage.checkpoint()
