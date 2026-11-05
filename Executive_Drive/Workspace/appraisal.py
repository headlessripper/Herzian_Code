"""Appraisal Alpha's one comprehension per turn.

A single model-driven read of the moment that every judgment gate consumes,
replacing the scattered word-lists and frozen thresholds. Hybrid engine: one
bounded LLM json call for the language fields, the embedder for relevance, the
PC-net surprise for novelty. Fail-soft: any error yields a degraded appraisal
from the cheap signals so a turn never breaks."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from Core.config import setting
from Core.system_msg import msg

log = logging.getLogger("alpha.appraisal")

_MAX_CONCEPTS = setting("ALPHA_APPRAISAL_MAX_CONCEPTS", 8, "Concepts an appraisal may name per turn.")
_MAX_FACTS = setting("ALPHA_APPRAISAL_MAX_FACTS", 6, "Salient facts an appraisal may extract per turn.")
MAX_TOKENS = setting("ALPHA_APPRAISAL_MAX_TOKENS", 200, "Token budget for the per-turn appraisal.")
ENCODE_BASE_MEANINGFUL = setting("ALPHA_APPRAISAL_ENCODE_BASE_MEANINGFUL", 0.6,
                                 "Encode pressure for a problem, request or self-disclosure.")
ENCODE_BASE_CHAT = setting("ALPHA_APPRAISAL_ENCODE_BASE_CHAT", 0.3,
                           "Encode pressure for ordinary chat.")
RELEVANCE_RECALLED = setting("ALPHA_APPRAISAL_RELEVANCE_RECALLED", 5,
                             "Recalled memories compared against the turn for relevance.")
HISTORY_CHARS = setting("ALPHA_APPRAISAL_HISTORY_CHARS", 800,
                        "Recent conversation the appraisal sees, so a reply like 'yes it does' is read in context.")
_VALID_INTENTS = {"chat", "question", "problem", "request", "self_disclosure"}

_SYS = msg("workspace/appraisal")


def _clamp(x, lo, hi):
    try:
        return max(lo, min(hi, float(x)))
    except (TypeError, ValueError):
        return lo


def _str_list(v, cap):
    if not isinstance(v, list):
        return []
    out = [s.strip() for s in v if isinstance(s, str) and s.strip()]
    return out[:cap]


@dataclass
class Appraisal:
    intent: str = "chat"
    task_type: str | None = None
    concepts: list[str] = field(default_factory=list)
    sentiment: float = 0.0
    emotion: str | None = None
    salient_facts: list[str] = field(default_factory=list)
    worth_remembering: float = 0.0
    novelty: float = 0.0
    needs_reasoning: bool = False
    relevance: float = 0.0
    degraded: bool = False
    contradicts: float = 0.0       # Phase 11: the turn breaks a belief about the speaker
    speaker_name: str | None = None      # Phase 15-C: a name they give for themselves
    speaker_new: bool = False            # they say they are someone else
    speaker_relation: str | None = None  # how they relate to someone ("Nate's brother")
    changes: list[tuple[str, str]] = field(default_factory=list)   # 15-D: (what was believed, what is true now)
    follow_up: tuple[str, str, float] | None = None              # 15-E: (about, ask, after days)


class Appraiser:
    def __init__(self, llm, embedder, *, max_tokens: int = MAX_TOKENS):
        self.llm = llm
        self.embedder = embedder
        self.max_tokens = max_tokens

    def appraise(self, user_text, recalled, history, surprise=None, known: str = "") -> Appraisal:
        novelty = _clamp(surprise, 0.0, 1.0) if surprise is not None else 0.0
        relevance = self._relevance(user_text, recalled)
        try:
            recent = (history or "").strip()[-HISTORY_CHARS:] if isinstance(history, str) else ""
            data = self.llm.json(
                (f"Recent conversation (for context only; judge the turn):\n{recent}\n\n" if recent else "")
                + f"Turn: {user_text}" + (f"\nWhat you believe about the speaker:\n{known}" if known else ""),
                system=_SYS,
                max_tokens=self.max_tokens, temperature=0.0,
            )
            if not isinstance(data, dict):
                raise ValueError("appraisal not a dict")
        except Exception as e:
            log.error("appraisal failed, degrading: %s", e)
            return Appraisal(novelty=novelty, relevance=relevance,
                             worth_remembering=novelty, degraded=True)

        # An empty dict is not a valid read: it means the model returned nothing
        # parseable (e.g. a reasoning model that spent its whole budget inside
        # <think> and never emitted the JSON). Degrade honestly on the cheap
        # signals instead of masquerading as a confident intent=chat appraisal.
        if not data:
            log.error("appraisal empty, degrading")
            return Appraisal(novelty=novelty, relevance=relevance,
                             worth_remembering=novelty, degraded=True)

        intent = data.get("intent")
        intent = intent if intent in _VALID_INTENTS else "chat"
        task_type = data.get("task_type")
        task_type = task_type if isinstance(task_type, str) and task_type else None
        emotion = data.get("emotion")
        emotion = emotion if isinstance(emotion, str) and emotion else None
        concepts = _str_list(data.get("concepts"), _MAX_CONCEPTS)
        sentiment = _clamp(data.get("sentiment", 0.0), -1.0, 1.0)
        salient = _str_list(data.get("salient_facts"), _MAX_FACTS)
        needs_reasoning = bool(data.get("needs_reasoning", False))
        contradicts = _clamp(data.get("contradicts", 0.0), 0.0, 1.0) if known else 0.0
        changes = []
        for ch in (data.get("changes") or [])[:3] if known and isinstance(data.get("changes"), list) else []:
            if isinstance(ch, dict) and isinstance(ch.get("was"), str) and isinstance(ch.get("now"), str) \
                    and ch["was"].strip() and ch["now"].strip():
                changes.append((ch["was"].strip()[:200], ch["now"].strip()[:200]))
        fu = data.get("follow_up") if isinstance(data.get("follow_up"), dict) else None
        follow_up = None
        if fu and isinstance(fu.get("about"), str) and isinstance(fu.get("ask"), str) and fu["about"].strip():
            try:
                days = max(0.0, min(60.0, float(fu.get("after_days", 1) or 1)))
            except (TypeError, ValueError):
                days = 1.0
            follow_up = (fu["about"].strip()[:120], fu["ask"].strip()[:200], days)
        spk = data.get("speaker") if isinstance(data.get("speaker"), dict) else {}
        sname = spk.get("name") if isinstance(spk.get("name"), str) and spk.get("name").strip() else None
        srel = spk.get("relation") if isinstance(spk.get("relation"), str) and spk.get("relation").strip() else None

        # Encode pressure fuses the model's judgment with novelty and relevance.
        base = (ENCODE_BASE_MEANINGFUL if intent in {"problem", "self_disclosure", "request"}
                else ENCODE_BASE_CHAT)
        worth = _clamp(max(base, novelty, abs(sentiment)), 0.0, 1.0)

        return Appraisal(
            intent=intent, task_type=task_type, concepts=concepts,
            sentiment=sentiment, emotion=emotion, salient_facts=salient,
            worth_remembering=worth, novelty=novelty,
            needs_reasoning=needs_reasoning, relevance=relevance, degraded=False,
            contradicts=contradicts,
            speaker_name=sname.strip()[:40] if sname else None, speaker_new=bool(spk.get("new", False)),
            speaker_relation=srel.strip()[:80] if srel else None,
            changes=changes,
            follow_up=follow_up,
        )

    def concepts_of(self, text) -> list[str]:
        return self.appraise(text, [], "").concepts

    def relevance(self, user_text, recalled) -> float:
        """Public entry point for recomputing relevance against a specific
        recalled context, independent of `appraise()`'s own (necessarily
        stranded) `relevance` field. `process()` calls `appraise()` before
        recall runs, so `Appraisal.relevance` is always 0.0 at turn time;
        callers that need relevance against THIS turn's actual recall
        (e.g. `_reflect`'s predictive-usefulness learning) should call this
        instead. Delegates to `_relevance`; same fail-soft contract (returns
        0.0 on any error or empty `recalled`)."""
        try:
            return self._relevance(user_text, recalled)
        except Exception:
            return 0.0

    def _relevance(self, user_text, recalled) -> float:
        if not recalled:
            return 0.0
        try:
            import numpy as np
            q = self.embedder.embed(user_text)
            qn = np.linalg.norm(q)
            if qn == 0:
                return 0.0
            best = 0.0
            for r in recalled[:RELEVANCE_RECALLED]:
                v = self.embedder.embed(r)
                vn = np.linalg.norm(v)
                if vn:
                    best = max(best, float(np.dot(q, v) / (qn * vn)))
            return max(0.0, min(1.0, best))
        except Exception:
            return 0.0
