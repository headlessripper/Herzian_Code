"""The skill execution engine: skills (Claude Code format, e.g. Superpowers) are activated and enforced, not offered.

Listing skill names and hoping the model calls use_skill meant the Superpowers plugin's fifteen skills were never
used. Here the harness does what Claude Code's own skill loader does, and a bit more:

  discovery   every enabled skill's description ("Use when implementing any feature or bugfix ...") is matched
              against the task: stems and the description's trigger phrases, and meaning when an embedder is there;
  activation  the best matching skills' full text goes into the job's instructions (within a budget), named as
              active, so even a model that never calls use_skill follows them; using-superpowers style meta-skills
              that say "check for skills first" are satisfied by this;
  enforcement each active skill's hard requirements are read from its text (write the failing test first, run the
              tests, verify before claiming done, find the root cause before fixing) and checked against what the
              job actually did; a job that finishes with one unmet is sent back once to do it (skill_unmet);
  record      which skills were activated, followed and how the job ended, for the person and for learning.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from Core.config import setting

SKILL_AUTO = setting("HERZIAN_SKILL_AUTO", True, "Activate the skills that match a job's task by themselves (not only when the model calls use_skill).")
SKILL_ACTIVE_MAX = setting("HERZIAN_SKILL_ACTIVE_MAX", 2, "Skills activated at once for one job.")
SKILL_ACTIVE_CHARS = setting("HERZIAN_SKILL_ACTIVE_CHARS", 9000, "Characters of active skills' text a job's instructions carry.")
SKILL_MIN_SCORE = setting("HERZIAN_SKILL_MIN_SCORE", 0.18, "Least match between a task and a skill's description for the skill to activate.")
SKILL_ENFORCE = setting("HERZIAN_SKILL_ENFORCE", True, "Send a job back once when it finishes with an active skill's required steps undone.")

_WORD = re.compile(r"[a-z][a-z0-9]{2,}")
_STOP = set("the and for any use when you are with this that your before after into from what have has will can not "
            "all its it's but also only then than they them about which while where must should would could".split())
_SUFFIX = ("ations", "ation", "ings", "ing", "ies", "ers", "er", "ed", "es", "s", "ly")
# Words in a task that mean the same as words skill descriptions use.
_ALIAS = {"fix": "bug", "bugfix": "bug", "broken": "bug", "error": "bug", "crash": "bug", "failing": "fail", "fails": "fail",
          "implement": "feature", "add": "feature", "build": "feature", "create": "feature", "new": "feature",
          "refactor": "change", "test": "test", "tests": "test", "design": "creat", "idea": "creat", "brainstorm": "creat",
          "plan": "plan", "review": "review", "merge": "branch", "pr": "review", "done": "complet", "finish": "complet"}

# Requirements a skill's text can impose, how they are spotted in it, and the evidence that meets them.
REQUIREMENTS = {
    "test_first": (re.compile(r"(?i)write (?:the |a )?failing test|test[- ]driven|red[- ]green|test first|watch it fail"),
                   "write or change a test before the implementation"),
    "run_tests": (re.compile(r"(?i)run (?:the |all |your )?tests|tests? (?:must |should )?pass|verify the tests|see (?:it|them) pass"),
                  "run the tests and see them pass"),
    "verify": (re.compile(r"(?i)verif(?:y|ication) before (?:claiming|completion)|evidence before|run the verification|"
                          r"never claim .{0,40}(?:done|complete|fixed)"),
               "run a command that proves the work is done before saying it is"),
    "root_cause": (re.compile(r"(?i)root cause|reproduce (?:the )?(?:bug|failure|issue)|systematic(?:ally)? debug"),
                   "reproduce the failure and find its root cause before changing code"),
    "plan": (re.compile(r"(?i)write (?:a |the )?plan|implementation plan|break (?:it|the work) into"),
             "write down the plan (note_decision) before implementing"),
}
_TEST_TOOLS = ("run_tests", "run_pytest_args", "run_npm_test", "run_cargo_test", "run_go_test")


def _stem(w: str) -> str:
    for s in _SUFFIX:
        if len(w) > len(s) + 2 and w.endswith(s):
            return w[: -len(s)]
    return w


def _terms(text: str) -> set[str]:
    out = set()
    for w in _WORD.findall((text or "").lower()):
        if w in _STOP:
            continue
        out.add(_stem(_ALIAS.get(w, w)))
    return out


@dataclass
class SkillCard:
    name: str
    description: str
    load: object                        # () -> full text
    plugin: str = ""
    kind: str = "skill"
    requires: list[str] = field(default_factory=list)


class SkillEngine:
    def __init__(self, cards: list[SkillCard], embed=None):
        self.cards = {c.name: c for c in cards}
        self.embed = embed
        self.active: list[str] = []
        self.used: set[str] = set()
        self.enforced: set[str] = set()
        self.log: list[dict] = []
        n = max(1, len(cards))
        df: dict[str, int] = {}
        self._terms = {c.name: _terms(c.name.replace("-", " ") + " " + c.description) for c in cards}
        for t in self._terms.values():
            for w in t:
                df[w] = df.get(w, 0) + 1
        self._idf = {w: math.log(1 + n / d) for w, d in df.items()}

    @classmethod
    def from_skills(cls, skills: dict, embed=None) -> "SkillEngine":
        """From the plugins' skills (server/plugins.py Skill objects, keyed by name and plugin:name)."""
        seen, cards = set(), []
        for key, s in (skills or {}).items():
            if ":" in key or getattr(s, "path", key) in seen or getattr(s, "kind", "skill") != "skill":
                continue
            seen.add(getattr(s, "path", key))
            cards.append(SkillCard(s.name, getattr(s, "description", "") or "", s.body, getattr(s, "plugin", "")))
        return cls(cards, embed)

    # ---- discovery ---------------------------------------------------------------------------------
    def match(self, task: str, k: int | None = None) -> list[tuple[str, float]]:
        q = _terms(task)
        if not q or not self.cards:
            return []
        sims = {}
        if self.embed is not None:
            try:
                qv = [float(x) for x in self.embed(task[:2000])]
                for c in self.cards.values():
                    v = [float(x) for x in self.embed(c.description[:1000] or c.name)]
                    a = math.sqrt(sum(x * x for x in qv)) or 1.0
                    b = math.sqrt(sum(x * x for x in v)) or 1.0
                    sims[c.name] = sum(x * y for x, y in zip(qv, v)) / (a * b) if len(v) == len(qv) else 0.0
            except Exception:
                sims = {}
        out = []
        for c in self.cards.values():
            t = self._terms[c.name]
            hit = sum(self._idf.get(w, 0.0) for w in q & t)
            norm = math.sqrt(sum(self._idf.get(w, 0.0) ** 2 for w in t)) or 1.0
            lex = hit / norm
            meta = 0.25 if re.search(r"(?i)\b(?:before any|any (?:task|work|feature|bug)|you must use|always use|every)\b",
                                     c.description) else 0.0
            score = 0.6 * lex + 0.4 * max(0.0, sims.get(c.name, 0.0)) + meta * (lex > 0 or bool(sims))
            if score >= float(SKILL_MIN_SCORE):
                out.append((c.name, round(score, 3)))
        out.sort(key=lambda x: -x[1])
        return out[:int(k or SKILL_ACTIVE_MAX)]

    # ---- activation --------------------------------------------------------------------------------
    def activate(self, task: str) -> str:
        """The active skills' text for the job's instructions ("" when none applies or auto-activation is off)."""
        if not SKILL_AUTO:
            return ""
        picked = self.match(task)
        if not picked:
            return ""
        parts, used = [], 0
        for name, score in picked:
            c = self.cards[name]
            try:
                body = str(c.load())
            except Exception:
                continue
            room = int(SKILL_ACTIVE_CHARS) - used
            if room < 800:
                break
            body = body if len(body) <= room else body[:room] + "\n[... the rest: use_skill " + name + "]"
            c.requires = self.requirements(body)
            self.active.append(name)
            self.log.append({"skill": name, "score": score, "how": "auto"})
            parts.append(f"## Active skill: {name}\n{body}")
            used += len(body)
        if not parts:
            return ""
        return ("These skills apply to this task and are ACTIVE: follow them as written (they override your habits; "
                "where they name Claude Code tools, use yours: Skill -> use_skill, Task -> spawn_subagent or deploy_agent, "
                "TodoWrite -> note_decision, Bash -> run_command, Read/Write/Edit -> read_file/write_file/edit_file).\n\n"
                + "\n\n".join(parts))

    def note_used(self, name: str) -> None:
        """The model loaded a skill itself (use_skill): it becomes active, with its requirements."""
        c = self.cards.get(name) or self.cards.get(str(name).split(":")[-1])
        if c is None:
            return
        self.used.add(c.name)
        if c.name not in self.active:
            try:
                c.requires = self.requirements(str(c.load()))
            except Exception:
                c.requires = []
            self.active.append(c.name)
            self.log.append({"skill": c.name, "how": "use_skill"})

    @staticmethod
    def requirements(body: str) -> list[str]:
        return [k for k, (pat, _) in REQUIREMENTS.items() if pat.search(body or "")]

    # ---- enforcement -------------------------------------------------------------------------------
    @staticmethod
    def evidence(actions: list[dict], ran_tests: bool = False) -> set[str]:
        """What the job demonstrably did, from its action record."""
        test_path = re.compile(r"(?:^|[/\\])(?:tests?|__tests__|spec)[/\\]|(?:^|[/\\])test_|_test\.|\.test\.|\.spec\.")
        edits = [(i, str(a.get("target", "")).lower()) for i, a in enumerate(actions)
                 if a.get("tool") in ("write_file", "edit_file", "append_file") and a.get("status") == "done"]
        first_code = next((i for i, t in edits if not test_path.search(t)), None)
        first_test = next((i for i, t in edits if test_path.search(t)), None)
        got = set()
        if first_test is not None:
            got.add("test_changed")
            if first_code is None or first_test < first_code:
                got.add("test_first")
        first_edit = edits[0][0] if edits else None
        for i, a in enumerate(actions):
            tool, target = a.get("tool", ""), str(a.get("target", "")).lower()
            ok = a.get("status") == "done"
            is_test = tool in _TEST_TOOLS or (tool == "run_command" and re.search(r"test|pytest|jest|vitest|cargo|go test", target))
            if is_test:
                got.add("ran_tests" if ok else "ran_tests_failed")
                if not ok and (first_edit is None or i < first_edit):
                    got.add("root_cause")              # it reproduced the failure before it changed code
            if tool == "note_decision":
                got.add("plan")
            if ok and (is_test or tool in ("check_criteria", "run_command")) and (first_edit is None or i > first_edit):
                got.add("verify")
        if ran_tests:
            got |= {"ran_tests", "verify"}
        return got

    def unmet(self, actions: list[dict], ran_tests: bool = False, changed: bool = True) -> list[tuple[str, list[str]]]:
        """[(skill, [requirements not met])] for active skills, each enforced once. Nothing for a job that changed nothing."""
        if not SKILL_ENFORCE or not changed:
            return []
        have = self.evidence(actions, ran_tests)
        need_map = {"test_first": "test_changed", "run_tests": "ran_tests", "verify": "verify", "root_cause": "root_cause",
                    "plan": "plan"}
        out = []
        for name in self.active:
            if name in self.enforced:
                continue
            c = self.cards.get(name)
            miss = [REQUIREMENTS[r][1] for r in (c.requires if c else []) if need_map.get(r) not in have]
            if miss:
                self.enforced.add(name)
                out.append((name, miss))
        return out

    def state(self) -> dict:
        return {"active": list(self.active), "used": sorted(self.used), "enforced": sorted(self.enforced), "log": self.log[-20:]}
