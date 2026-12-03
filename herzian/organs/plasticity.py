"""Plasticity, under learning governance (spec §4.6).

Remembering that something failed is not learning. Here a prediction error (a test
that passed before Alpha's change and failed after it) becomes a Lesson that changes
what Alpha does next time: it is shown to the cortex as a rule, and it adds a check
Alpha runs before it accepts its own work.

Governance:
  * one experience makes a *provisional* lesson: scoped, low confidence, active at once
  * supporting outcomes promote it to *established*; contradicting ones demote it
  * every change is a new version; history is kept; rollback is one call
  * lessons from real users' sessions can be quarantined (never promoted without validation)
  * task-local knowledge never becomes a lesson
"""
from __future__ import annotations

from dataclasses import asdict, dataclass, field

from Core.config import setting
from Core.system_msg import render

from ..contract import new_id, now
from ..core.internal import InternalModel, first_json
from ..instruments.cortex import CortexError, Usage
from ..instruments.tools import TestRun
from .store import default_embedder, load_json, ranked, save_json

LESSON_K = setting("HERZIAN_LESSON_K", 2, "Lessons applied to one objective at most.")
LESSON_MATCH_MIN = setting("HERZIAN_LESSON_MATCH_MIN", 0.35, "Similarity a lesson's scope needs to apply.")
LESSON_CONFIDENCE = setting("HERZIAN_LESSON_CONFIDENCE", 0.3, "Confidence of a new, provisional lesson.")
LESSON_STEP = setting("HERZIAN_LESSON_STEP", 0.2, "Confidence a supporting or contradicting outcome moves.")
LESSON_PROMOTE_AFTER = setting("HERZIAN_LESSON_PROMOTE_AFTER", 2,
                               "Supporting (or contradicting) outcomes that promote (or demote) a lesson.")
LESSON_MAX_TOKENS = setting("HERZIAN_LESSON_MAX_TOKENS", 300, "Token budget for forming a lesson.")
LESSON_CUE_SCORE = setting("HERZIAN_LESSON_CUE_SCORE", 0.5,
                           "Match score a lesson gets when the task's code shows the lesson's mechanism.")
LESSON_EVIDENCE_CHARS = setting("HERZIAN_LESSON_EVIDENCE_CHARS", 1500,
                                "Characters of the failing tests' source shown when a lesson is formed.")

STATUSES = ("provisional", "established", "demoted", "rolled_back", "task-local", "quarantined")
ACTIVE = ("provisional", "established", "quarantined")
KEYS = ("situation", "mistake", "rule", "check")
# what caused a mistake, in a vocabulary shared with the code scan (organs/world.mechanisms)
MECHANISMS = ("shared-mutable-state", "mutating-helper", "interface-change", "missing-dependency", "other")
_CUE_WORDS = (
    ("shared-mutable-state", ("in place", "in-place", "mutat", "shared", "copy", "copies", "alias", "modif")),
    ("interface-change", ("rename", "signature", "callers", "interface", "argument order", "return type")),
    ("missing-dependency", ("import", "dependency", "not installed", "module not found")),
)


def classify_mechanism(content: dict) -> str:
    """The lesson's own mechanism if it is a known one, else one read from its words."""
    m = str(content.get("mechanism", "")).strip().lower()
    if m in MECHANISMS:
        return m
    text = " ".join(str(content.get(k, "")) for k in ("mistake", "rule", "check")).lower()
    for mech, words in _CUE_WORDS:
        if any(w in text for w in words):
            return mech
    return "other"


@dataclass
class Lesson:
    id: str
    version: int
    kind: str                       # knowledge | procedure | parameter | neural checkpoint | forged tool
    content: dict
    scope_text: str
    provenance: dict
    evidence: dict = field(default_factory=lambda: {"supporting": [], "contradicting": []})
    confidence: float = LESSON_CONFIDENCE
    status: str = "provisional"
    quarantined_for: str = ""       # a user id: applies only to that user's projects


class LessonStore:
    def __init__(self, path: str, embedder=None):
        self.path = path
        self.embedder = embedder or default_embedder()
        raw = load_json(path, {"versions": []})
        self.versions = [Lesson(**v) for v in raw.get("versions", [])]

    def _save(self):
        save_json(self.path, {"versions": [asdict(v) for v in self.versions]})

    def _latest(self) -> dict[str, Lesson]:
        out: dict[str, Lesson] = {}
        for v in self.versions:
            out[v.id] = v
        return out

    def _bump(self, old: Lesson, **changes) -> Lesson:
        d = asdict(old)
        d.update(changes)
        d["version"] = old.version + 1
        d["evidence"] = {k: list(v) for k, v in d["evidence"].items()}
        new = Lesson(**d)
        self.versions.append(new)
        self._save()
        return new

    def add_provisional(self, content: dict, scope_text: str, provenance: dict, kind: str = "procedure",
                        quarantine_for: str = "") -> Lesson:
        l = Lesson(new_id("lesson"), 1, kind, dict(content), scope_text, dict(provenance),
                   status="quarantined" if quarantine_for else "provisional", quarantined_for=quarantine_for)
        self.versions.append(l)
        self._save()
        return l

    def get(self, lid: str) -> Lesson:
        l = self._latest().get(lid)
        if l is None:
            raise KeyError(lid)
        return l

    def all(self) -> list[Lesson]:
        return list(self._latest().values())

    def history(self, lid: str) -> list[Lesson]:
        return [v for v in self.versions if v.id == lid]

    def match(self, text: str, k: int = LESSON_K, user: str = "", cues: set[str] | frozenset = frozenset()) -> list[Lesson]:
        """Active lessons whose scope is like the task's text, or whose mechanism is among
        the cues the task's code shows (a cue match counts as LESSON_CUE_SCORE)."""
        pool = [l for l in self.all() if l.status in ACTIVE and (l.status != "quarantined" or l.quarantined_for == user)]
        scores = {l.id: s for l, s in ranked(self.embedder, text, pool, lambda l: l.scope_text, LESSON_MATCH_MIN, len(pool))}
        for l in pool:
            if cues and l.content.get("mechanism") in cues:
                scores[l.id] = max(scores.get(l.id, 0.0), LESSON_CUE_SCORE)
        order = sorted((l for l in pool if l.id in scores), key=lambda l: -scores[l.id])
        return order[:k]

    def purge(self, lid: str) -> int:
        """Erase a lesson and all its versions for good (rollback keeps it, marked)."""
        before = len(self.versions)
        self.versions = [v for v in self.versions if v.id != lid]
        if len(self.versions) == before:
            raise KeyError(lid)
        self._save()
        return before - len(self.versions)

    def rollback(self, lid: str) -> Lesson:
        return self._bump(self.get(lid), status="rolled_back")

    def restore(self, lid: str, version: int) -> Lesson:
        old = next(v for v in self.versions if v.id == lid and v.version == version)
        return self._bump(self.get(lid), **{k: getattr(old, k) for k in ("content", "scope_text", "status", "confidence")})

    def record_outcome(self, lid: str, episode_id: str, supported: bool) -> Lesson:
        l = self.get(lid)
        ev = {k: list(v) for k, v in l.evidence.items()}
        if supported:
            ev["supporting"].append(episode_id)
            conf = min(1.0, l.confidence + LESSON_STEP)
            status = "established" if (len(ev["supporting"]) >= LESSON_PROMOTE_AFTER and l.status == "provisional") else l.status
        else:
            ev["contradicting"].append(episode_id)
            conf = max(0.0, l.confidence - LESSON_STEP)
            status = "demoted" if (conf <= 0 or len(ev["contradicting"]) >= LESSON_PROMOTE_AFTER) else l.status
        return self._bump(l, evidence=ev, confidence=round(conf, 4), status=status)

    def judge(self, lesson_ids: list[str], episode_id: str, ok: bool) -> list[Lesson]:
        """A verdict on one episode (from a user or CI): every lesson used in it is
        supported if the work was right, contradicted if it was not."""
        return [self.record_outcome(lid, episode_id, supported=ok) for lid in lesson_ids]

    def contradictions(self) -> list[tuple[str, str]]:
        """Pairs of active lessons about the same situation whose rules disagree."""
        act = [l for l in self.all() if l.status in ACTIVE]
        out = []
        for i, a in enumerate(act):
            for b in act[i + 1:]:
                if ranked(self.embedder, a.scope_text, [b], lambda x: x.scope_text, 0.9, 1) and \
                        a.content.get("rule") != b.content.get("rule"):
                    out.append((a.id, b.id))
        return out


def discrepancy(baseline: TestRun, seen: list[TestRun]) -> list[str]:
    """Tests that passed before Alpha's change and failed in any later run: the
    prediction 'existing behaviour keeps working' was wrong. A timeout breaks every
    baseline pass; tests new since the baseline do not count."""
    broke: set[str] = set()
    base = set(baseline.passed)
    for run in seen:
        if run.timed_out:
            broke |= base
        else:
            broke |= base & set(run.failed)
            if run.full and (run.passed or run.failed):     # a test that vanished from a full run broke too
                broke |= {t for t in base if t not in run.passed}
    return sorted(broke)


def form_lesson(internal: InternalModel, objective: str, diff: str, broken: list[str],
                evidence: str = "") -> tuple[dict | None, Usage]:
    """Ask the internal model to turn the mistake into a general lesson. It sees the
    failing tests' source (what behaviour broke, not only the test's name) and must
    name the mechanism from MECHANISMS."""
    prompt = render("alpha_code/form_lesson", objective=objective, diff=diff[:3000] or "(no diff)",
                    broken=", ".join(broken) or "(none)",
                    evidence=evidence[:LESSON_EVIDENCE_CHARS] or "(not available)",
                    mechanisms=", ".join(MECHANISMS))
    try:
        text, usage = internal.complete([{"role": "user", "content": prompt}], LESSON_MAX_TOKENS)
    except CortexError:
        return None, Usage()
    d = first_json(text)
    if not isinstance(d, dict) or not all(isinstance(d.get(k), str) and d.get(k).strip() for k in KEYS):
        return None, usage
    out = {k: d[k].strip() for k in KEYS}
    out["mechanism"] = classify_mechanism({**out, "mechanism": d.get("mechanism", "")})
    return out, usage


def native_lesson(objective: str, broken: list[str]) -> dict:
    """Without a language model: a lesson built from the facts alone."""
    return {"situation": objective[:300],
            "mistake": "the change broke existing behaviour: " + ", ".join(broken[:5]),
            "rule": "before finishing, run the full test suite and keep every test that passed before passing",
            "check": "every test that passed before the change still passes: " + ", ".join(broken[:5]),
            "mechanism": "other"}


class Plasticity:
    """Turns prediction errors into governed lessons."""

    def __init__(self, lessons: LessonStore, internal: InternalModel, quarantine_for: str = ""):
        self.lessons = lessons
        self.internal = internal
        self.quarantine_for = quarantine_for

    def learn(self, objective: str, scope: str, diff: str, broken: list[str], episode_id: str,
              instrument: str, evidence: str = "") -> tuple[Lesson | None, Usage]:
        if not broken:
            return None, Usage()
        content, usage = form_lesson(self.internal, objective, diff, broken, evidence)
        if content is None:
            content = native_lesson(objective, broken)
        content["broken"] = ", ".join(broken)
        l = self.lessons.add_provisional(content, scope, {"episode": episode_id, "instrument": instrument,
                                                          "internal": self.internal.model_id, "time": now()},
                                         quarantine_for=self.quarantine_for)
        return l, usage
