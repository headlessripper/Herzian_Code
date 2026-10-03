"""Health check (Phase 15-P): are the organs' signals alive?

Each organ hands numbers to others (surprise to affect, affect to salience,
...). A signal pinned at a bound, never changing, or never firing carries no
information, and nothing else notices: arousal stuck at 1.0, contradictions
stuck, unexpected surprise unable to reach 0.4. This reads a mind's turn
telemetry (read-only) and flags such signals."""
from __future__ import annotations

import os
import statistics

from Core.config import setting

MIN_N = setting("ALPHA_HEALTH_MIN_N", 20, "Values a signal needs before the health check judges it.")
SATURATED = setting("ALPHA_HEALTH_SATURATED", 0.8, "Share of values at a bound that marks a signal saturated.")
CONSTANT = setting("ALPHA_HEALTH_CONSTANT", 0.02, "Spread below which a signal counts as constant.")
DEAD = setting("ALPHA_HEALTH_DEAD", 0.05, "A signal that never rises above this has never fired.")
EDGE = 0.02

# name -> (how to read it from a turn row, lower bound, upper bound, should it ever fire?)
# (Social need is not here: a turn always sates it, so at turn time it reads 0 by design.)
SIGNALS = {
    "surprise": (lambda r: r.get("surprise"), 0.0, 1.0, True),
    "unexpected surprise": (lambda r: r.get("unexpected"), 0.0, 1.0, True),
    "valence": (lambda r: r.get("valence"), -1.0, 1.0, False),
    "arousal": (lambda r: r.get("arousal"), 0.0, 1.0, True),
    "mood": (lambda r: r.get("mood"), -1.0, 1.0, False),
    "volatility": (lambda r: r.get("volatility"), 0.0, 1.0, True),
    "relevance": (lambda r: r.get("relevance"), 0.0, 1.0, True),
    "curiosity": (lambda r: (r.get("drives") or {}).get("curiosity"), 0.0, 1.0, True),
    "boredom": (lambda r: (r.get("drives") or {}).get("boredom"), 0.0, 1.0, True),
    "contradictions": (lambda r: r.get("contradicts"), 0.0, 1.0, False),
    "who is talking (sure)": (lambda r: r.get("person_p"), 0.0, 1.0, False),
    "predictor skill": (lambda r: (r.get("pc") or {}).get("skill_copy"), -1.0, 1.0, False),
}


def _num(v):
    try:
        f = float(v)
        return f if f == f else None
    except (TypeError, ValueError):
        return None


def judge(values: list[float], lo: float, hi: float, should_fire: bool) -> list[str]:
    """Flags for one series: saturated, constant, dead (empty if healthy or too few)."""
    if len(values) < MIN_N:
        return []
    flags = []
    at_edge = sum(1 for v in values if v <= lo + EDGE or v >= hi - EDGE) / len(values)
    if at_edge >= SATURATED:
        flags.append(f"saturated ({at_edge:.0%} at a bound)")
    spread = statistics.pstdev(values)
    if spread < CONSTANT:
        flags.append(f"constant (spread {spread:.3f})")
    if should_fire and max(values) <= DEAD:
        flags.append("dead (never fired)")
    return flags


def health(state_dir: str, since: float | None = None) -> list[dict]:
    """One row per signal: n, mean, spread, min, max, flags."""
    from Core import telemetry
    rows = telemetry.read("turn", since=since, path=os.path.join(state_dir, "telemetry.sqlite"))
    out = []
    for name, (get, lo, hi, fire) in SIGNALS.items():
        vals = [v for v in (_num(get(r)) for r in rows) if v is not None]
        out.append({"signal": name, "n": len(vals),
                    "mean": statistics.fmean(vals) if vals else None,
                    "spread": statistics.pstdev(vals) if len(vals) > 1 else None,
                    "min": min(vals) if vals else None, "max": max(vals) if vals else None,
                    "flags": judge(vals, lo, hi, fire)})
    return out


def render(rows: list[dict], where: str) -> str:
    f = lambda v: "-" if v is None else f"{v:.2f}"
    lines = [f"signal health: {where}", "",
             f"{'signal':<24}{'n':>6}{'mean':>8}{'spread':>8}{'min':>8}{'max':>8}  flags", "-" * 90]
    for r in rows:
        lines.append(f"{r['signal']:<24}{r['n']:>6}{f(r['mean']):>8}{f(r['spread']):>8}{f(r['min']):>8}"
                     f"{f(r['max']):>8}  {'; '.join(r['flags']) or ('ok' if r['n'] >= MIN_N else 'too few')}")
    bad = [r["signal"] for r in rows if r["flags"]]
    lines += ["", f"{len(bad)} unhealthy: {', '.join(bad)}" if bad else "all judged signals look alive"]
    return "\n".join(lines)
