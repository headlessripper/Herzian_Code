"""The Executive drive's task organs: Goals, Imagination and Inquiry.

  Goals        objectives with done-when criteria; never "done" while a criterion fails.
  Imagination  before Alpha accepts its own change, it simulates the consequences: the
               world model's predicted tests and hazards, plus the checks its lessons and
               procedures carry. The foresight changes what the review pass does.
  Inquiry      sorts uncertainty into harmless (decide and record), resolvable by
               investigation (look in the repo), and consequential (ask the person).
"""
from __future__ import annotations

import re
import subprocess
from dataclasses import dataclass

from Core.config import setting

from ..contract import Criterion, Objective
from ..instruments.tools import TestRun, Workspace

CRITERION_TIMEOUT_S = setting("HERZIAN_CRITERION_TIMEOUT_S", 120.0, "Seconds a done-when check may run.")


# ---- Goals --------------------------------------------------------------------------------

class Goals:
    def __init__(self, objective: Objective, default_tests: bool = True):
        self.objective = objective
        if not objective.criteria and default_tests:
            objective.criteria = [Criterion("tests", "the tests pass", "pytest")]

    def check(self, ws: Workspace, final: TestRun | None = None, broken: list[str] | None = None) -> list[Criterion]:
        for c in self.objective.criteria:
            if c.command in ("pytest", "tests", ""):
                run = final or ws.run_tests()
                c.last = "pass" if (run.ok and run.passed) else "fail"
            elif c.command == "syntax" or c.command.startswith("check:"):
                continue                       # verification's own records, not shell commands
            else:
                try:
                    r = subprocess.run(c.command, cwd=ws.root, shell=True, capture_output=True,
                                       timeout=CRITERION_TIMEOUT_S)
                    c.last = "pass" if r.returncode == 0 else "fail"
                except subprocess.TimeoutExpired:
                    c.last = "fail"
        if broken:
            self.objective.criteria.append(Criterion("no-regressions", "existing behaviour still works", "", "fail")) \
                if not any(c.id == "no-regressions" for c in self.objective.criteria) else None
            for c in self.objective.criteria:
                if c.id == "no-regressions":
                    c.last = "fail"
        return self.objective.criteria

    def done(self) -> bool:
        return all(c.last == "pass" for c in self.objective.criteria)

    def failing(self) -> list[str]:
        return [c.label for c in self.objective.criteria if c.last != "pass"]


# ---- Imagination -----------------------------------------------------------------------------

@dataclass
class Foresight:
    hazards: list[str]
    tests: list[str]
    checks: list[str]

    def render(self) -> str:
        parts = []
        if self.hazards:
            parts.append("Foreseen risks:\n" + "\n".join(f"- {h}" for h in self.hazards))
        if self.tests:
            parts.append("Tests your change can affect: " + ", ".join(self.tests))
        if self.checks:
            parts.append("Checks from your own past experience:\n" + "\n".join(f"- {c}" for c in self.checks))
        return "\n".join(parts)


class Imagination:
    def __init__(self, world, enabled_world: bool = True):
        self.world = world
        self.enabled_world = enabled_world

    def foresee(self, changed: list[str], lesson_checks: list[str], proc_steps: list[str]) -> Foresight:
        hazards, tests = [], []
        if self.world is not None and self.enabled_world:
            for path in changed:
                if path.endswith(".py"):
                    p = self.world.predict(path)
                    hazards += [h for h in p.hazards if h not in hazards]
                    tests += [t for t in p.tests if t not in tests]
        return Foresight(hazards, tests, list(lesson_checks) + list(proc_steps))


# ---- Inquiry ---------------------------------------------------------------------------------

_CONSEQUENTIAL = re.compile(r"\b(delete|remove|drop|overwrite|migrat|breaking|public api|data loss|"
                            r"which (one|version|behaviou?r)|should (it|i|we)|requirement|spec|expected)\b", re.I)
_HARMLESS = re.compile(r"\b(name|naming|style|format|indent|comment|wording|order of|color of|colour)\b", re.I)
_LOCATABLE = re.compile(r"\b(where|which file|what (does|is)|how (does|is)|defined|exists?|called)\b", re.I)


class Inquiry:
    """Asks only when uncertainty materially affects the result."""

    def __init__(self, ask_person=None):
        self.ask_person = ask_person          # (question, why) -> answer text, or None
        self.asked = 0
        self.decided = 0
        self.investigated = 0

    def classify(self, question: str, why: str = "") -> str:
        text = f"{question} {why}"
        if _LOCATABLE.search(text) and not _CONSEQUENTIAL.search(text):
            return "investigate"
        if _HARMLESS.search(text) and not _CONSEQUENTIAL.search(text):
            return "harmless"
        if _CONSEQUENTIAL.search(text):
            return "consequential"
        return "harmless"

    def handle(self, question: str, why: str = "") -> str:
        kind = self.classify(question, why)
        if kind == "investigate":
            self.investigated += 1
            return ("Inquiry: this can be answered from the repo. Use read_file, grep or find_symbol "
                    "instead of asking the person.")
        if kind == "harmless" or self.ask_person is None:
            self.decided += 1
            return ("Inquiry: this does not change the outcome. Choose the option that matches the "
                    "repo's existing conventions, record it with note_decision, and continue.")
        self.asked += 1
        answer = self.ask_person(question, why)
        return f"The person answered: {answer}" if answer else "The person did not answer; choose the safest option."
