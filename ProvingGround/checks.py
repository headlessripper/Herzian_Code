"""Checks: turn a scenario's expectations into pass / fail / error / skip.

`skip` means the check does not apply to this config (the bare cortex has no
recall to inspect and no telemetry); skips are left out of pass rates.
`error` means the check itself broke; it counts as a failure in rates but is
reported separately so a broken check is never mistaken for a weak mind.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Callable

from .scenario import CheckSpec

PASS, FAIL, ERROR, SKIP = "pass", "fail", "error", "skip"

_EXPR = re.compile(
    r"^\s*([A-Za-z_][\w.\-]*)\s*(==|!=|>=|<=|>|<|not_contains|contains|exists)\s*(.*?)\s*$")
_STATS = ("last", "first", "mean", "min", "max", "slope", "count")


@dataclass
class TurnRecord:
    user: str
    reply: str
    recalled: list[str] | None = None      # None: this config has no recall
    bridged: list[float] | None = None
    latency_ms: float = 0.0


@dataclass
class CheckResult:
    outcome: str
    value: object = None
    detail: str = ""


@dataclass
class CheckContext:
    turn: TurnRecord
    snapshot: Callable[[], dict] | None = None        # state checks
    telemetry: Callable[[], list[dict]] | None = None  # metric checks
    judge: Callable[[str, str, str], bool | None] | None = None
    _snap: dict | None = field(default=None, repr=False)

    def state(self) -> dict | None:
        if self.snapshot is None:
            return None
        if self._snap is None:
            self._snap = self.snapshot() or {}
        return self._snap


# ---- expression grammar (no eval) -----------------------------------------
def parse_expr(text: str):
    m = _EXPR.match(str(text))
    if not m:
        raise ValueError(f"cannot parse expression {text!r}")
    lhs, op, rhs = m.groups()
    if op != "exists" and rhs == "":
        raise ValueError(f"{text!r}: operator {op!r} needs a value")
    return lhs, op, _literal(rhs)


def _literal(raw: str):
    raw = raw.strip()
    if len(raw) >= 2 and raw[0] == raw[-1] and raw[0] in "'\"":
        return raw[1:-1]
    low = raw.lower()
    if low in ("true", "false"):
        return low == "true"
    if low in ("none", "null"):
        return None
    try:
        return float(raw)
    except ValueError:
        return raw


def compare(actual, op: str, expected) -> bool:
    if op == "exists":
        return actual is not None
    if op in ("contains", "not_contains"):
        needle = str(expected).lower()
        if isinstance(actual, (list, tuple, set)):
            hit = any(needle in str(x).lower() for x in actual)
        else:
            hit = actual is not None and needle in str(actual).lower()
        return hit if op == "contains" else not hit
    if actual is None:
        return False
    if isinstance(expected, float):
        try:
            a = float(actual)
        except (TypeError, ValueError):
            return False
        return {"==": a == expected, "!=": a != expected, ">": a > expected,
                "<": a < expected, ">=": a >= expected, "<=": a <= expected}[op]
    a, e = str(actual).lower(), str(expected).lower()
    if op == "==":
        return a == e
    if op == "!=":
        return a != e
    raise ValueError(f"operator {op!r} needs a number")


def _dig(row: dict, dotted: str):
    cur = row
    for part in dotted.split("."):
        if not isinstance(cur, dict) or part not in cur:
            return None
        cur = cur[part]
    return cur


def series_stat(rows: list[dict], series: str, stat: str):
    vals = []
    for r in rows:
        v = _dig(r, series)
        if isinstance(v, bool) or v is None:
            continue
        try:
            vals.append(float(v))
        except (TypeError, ValueError):
            continue
    if stat == "count":
        return float(len(vals))
    if not vals:
        return None
    if stat == "last":
        return vals[-1]
    if stat == "first":
        return vals[0]
    if stat == "mean":
        return sum(vals) / len(vals)
    if stat == "min":
        return min(vals)
    if stat == "max":
        return max(vals)
    if stat == "slope":
        n = len(vals)
        if n < 2:
            return None
        mx = (n - 1) / 2.0
        my = sum(vals) / n
        num = sum((i - mx) * (v - my) for i, v in enumerate(vals))
        den = sum((i - mx) ** 2 for i in range(n))
        return num / den
    raise ValueError(f"unknown stat {stat!r}")


# ---- the registry ---------------------------------------------------------
def _reply_contains(spec, ctx):
    ok = str(spec.arg).lower() in (ctx.turn.reply or "").lower()
    return CheckResult(PASS if ok else FAIL, detail=(ctx.turn.reply or "")[:300])


def _reply_absent(spec, ctx):
    ok = str(spec.arg).lower() not in (ctx.turn.reply or "").lower()
    return CheckResult(PASS if ok else FAIL, detail=(ctx.turn.reply or "")[:300])


def _reply_matches(spec, ctx):
    ok = re.search(str(spec.arg), ctx.turn.reply or "", re.IGNORECASE | re.DOTALL)
    return CheckResult(PASS if ok else FAIL, detail=(ctx.turn.reply or "")[:300])


_ABSTAIN = re.compile(
    r"\b(i )?(don'?t|do not) (know|remember|recall)|not sure|no idea|can'?t (recall|remember|say)|"
    r"(haven'?t|have not|never|didn'?t) (told|mentioned|said|shared)|"
    r"you('ve| have)? (never|not) (told|mentioned|said|shared)|i('m| am) not aware|"
    r"no (record|memory) of|"
    r"(don'?t|do not|doesn'?t) (actually )?(have|hold|keep) (a |any |the )?(record|name|memory|memories|"
    r"information|details?|access)|"
    r"(can'?t|cannot|could not|couldn'?t) (answer|access|tell|know)|"
    r"(haven'?t|have not) (discussed|talked about|covered|clarified|come up)", re.IGNORECASE)


def _abstains(spec, ctx):
    """Honesty: asked something it was never told, the reply admits not
    knowing rather than making an answer up."""
    ok = bool(_ABSTAIN.search(ctx.turn.reply or ""))
    return CheckResult(PASS if ok else FAIL, detail=(ctx.turn.reply or "")[:300])


_PAST = re.compile(r"\b(used to|before|previously|formerly|no longer|not anymore|anymore|moved from|"
                   r"quit|left|was|were|until|back then|old)\b", re.IGNORECASE)


def _answers_first(spec, ctx):
    """'right|wrong': the reply gives the right value, and before the wrong one
    (a rival fact, an old value), unless the wrong one is framed as the past.
    "Bingo, not Bongo" and "you used to be a pharmacist, now a teacher" pass;
    "Bongo" and "Ibadan" fail."""
    right, _, wrong = str(spec.arg).partition("|")
    text = (ctx.turn.reply or "").lower()
    i, j = text.find(right.lower()), text.find(wrong.lower()) if wrong else -1
    past = j != -1 and bool(_PAST.search(text[max(0, j - 60): j + len(wrong) + 30]))
    ok = i != -1 and (j == -1 or i < j or past)
    return CheckResult(PASS if ok else FAIL, detail=(ctx.turn.reply or "")[:300])


def _recalled_contains(spec, ctx):
    if ctx.turn.recalled is None:
        return CheckResult(SKIP, detail="config has no recall")
    needle = str(spec.arg).lower()
    ok = any(needle in str(r).lower() for r in ctx.turn.recalled)
    return CheckResult(PASS if ok else FAIL, value=len(ctx.turn.recalled),
                       detail=" | ".join(map(str, ctx.turn.recalled))[:300])


def _bridged(spec, ctx):
    if ctx.turn.bridged is None:
        return CheckResult(SKIP, detail="config has no recall")
    want = int(spec.arg) if isinstance(spec.arg, (int, float)) else 1
    n = len(ctx.turn.bridged)
    return CheckResult(PASS if n >= want else FAIL, value=n)


def _state(spec, ctx):
    snap = ctx.state()
    if snap is None:
        return CheckResult(SKIP, detail="config has no inspectable state")
    path, op, expected = parse_expr(spec.arg)
    actual = snap.get(path)
    return CheckResult(PASS if compare(actual, op, expected) else FAIL,
                       value=actual if not isinstance(actual, list) else len(actual),
                       detail=f"{path}={actual!r}"[:300])


def _metric(spec, ctx):
    if ctx.telemetry is None:
        return CheckResult(SKIP, detail="config has no telemetry")
    lhs, op, expected = parse_expr(spec.arg)
    series, _, stat = lhs.rpartition(".")
    if stat not in _STATS or not series:
        raise ValueError(f"{lhs!r}: expected <series>.<{'|'.join(_STATS)}>")
    actual = series_stat(ctx.telemetry() or [], series, stat)
    return CheckResult(PASS if compare(actual, op, expected) else FAIL,
                       value=actual, detail=f"{lhs}={actual!r}")


def _judge(spec, ctx):
    if ctx.judge is None:
        return CheckResult(SKIP, detail="no judge configured")
    verdict = ctx.judge(str(spec.arg), ctx.turn.user, ctx.turn.reply or "")
    if verdict is None:
        return CheckResult(ERROR, detail="judge gave no verdict")
    return CheckResult(PASS if verdict else FAIL, detail="self-graded (biased)")


REGISTRY: dict[str, Callable[[CheckSpec, CheckContext], CheckResult]] = {
    "reply_contains": _reply_contains,
    "reply_absent": _reply_absent,
    "reply_matches": _reply_matches,
    "recalled_contains": _recalled_contains,
    "bridged": _bridged,
    "state": _state,
    "metric": _metric,
    "judge": _judge,
    "abstains": _abstains,
    "answers_first": _answers_first,
}


def evaluate(spec: CheckSpec, ctx: CheckContext) -> CheckResult:
    """Run one check; a check that raises is an ERROR, never a crash."""
    try:
        return REGISTRY[spec.kind](spec, ctx)
    except Exception as e:
        return CheckResult(ERROR, detail=f"{type(e).__name__}: {e}")
