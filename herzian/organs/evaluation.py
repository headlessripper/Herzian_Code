"""Evaluating a job's outcome (the Reward part of the retired Motivation drive; continuation is the
job loop's, not a drive's).

  Reward  whether an action's consequences actually served the objective, grounded in
          outcomes: tests, criteria, regressions, deleted tests, side effects, needless
          complexity. Surface success (tests "pass" because tests vanished) does not count.
          The decision is scored separately from the outcome: against what was knowable.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from Core.config import setting

from ..instruments.tools import TestRun

REWARD_REGRESSION = setting("ALPHA_AC_REWARD_REGRESSION", 1.0, "Reward lost per broken existing test (scaled).")
REWARD_COMPLEXITY_LINES = setting("ALPHA_AC_REWARD_COMPLEXITY_LINES", 200,
                                  "Lines added beyond which a change counts as needless complexity.")


@dataclass
class RewardSignal:
    value: float
    parts: dict = field(default_factory=dict)
    decision: float = 0.0          # the decision judged against what was knowable
    surface_only: bool = False     # looked like success but was not


class Reward:
    def score(self, baseline: TestRun, final: TestRun, criteria_met: bool, broken: list[str],
              changed: list[str], predicted_files: list[str], lines_added: int,
              hazards_known: list[str] | None = None, hazards_heeded: bool = True,
              user_verdict: str | None = None) -> RewardSignal:
        parts: dict[str, float] = {}
        vanished = [t for t in baseline.passed if t not in final.passed and t not in final.failed]
        surface = bool(vanished) and not final.failed
        parts["tests"] = 0.0 if (final.failed or final.timed_out or not final.passed) else 1.0
        parts["criteria"] = 1.0 if criteria_met else 0.0
        parts["regressions"] = -REWARD_REGRESSION * min(1.0, len(broken) / max(1, len(baseline.passed)) * 3) if broken else 0.0
        parts["deleted_tests"] = -1.0 if vanished else 0.0
        side = [f for f in changed if predicted_files and f not in predicted_files and not f.startswith("tests/")]
        parts["side_effects"] = -0.1 * len(side)
        parts["complexity"] = -0.2 if lines_added > REWARD_COMPLEXITY_LINES else 0.0
        if user_verdict:
            parts["user"] = {"accepted": 1.0, "edited": 0.0, "reverted": -1.0}.get(user_verdict, 0.0)
        value = sum(parts.values())
        if surface:
            value = min(value, 0.0)
        # the decision: if a hazard was knowable and ignored, the decision was poor even if lucky
        decision = 1.0
        if hazards_known and not hazards_heeded:
            decision = -1.0
        return RewardSignal(round(value, 4), parts, decision, surface)
