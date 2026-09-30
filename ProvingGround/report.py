"""Scoring: what each organ and the mind as a whole add over the bare cortex,
and what got worse since the last comparable run.

    organ_value[o] = rate(full) - rate(-o)       per check, then averaged
    mind_value     = rate(full) - rate(bare_llm) over checks both could attempt
"""
from __future__ import annotations

from collections import defaultdict

Rates = dict  # {(scenario, check, config): {"rate", "n", "errors"}}


def _by_check(rates: Rates) -> dict[tuple[str, str], dict[str, float]]:
    out: dict[tuple[str, str], dict[str, float]] = defaultdict(dict)
    for (scen, check, config), r in rates.items():
        out[(scen, check)][config] = r["rate"]
    return out


def _mean_delta(rates: Rates, a: str, b: str) -> tuple[float | None, int]:
    deltas = [cfgs[a] - cfgs[b] for cfgs in _by_check(rates).values()
              if a in cfgs and b in cfgs]
    if not deltas:
        return None, 0
    return sum(deltas) / len(deltas), len(deltas)


def mind_value(rates: Rates) -> tuple[float | None, int]:
    """(mean full - bare_llm over shared checks, number of checks compared)."""
    return _mean_delta(rates, "full", "bare_llm")


def organ_value(rates: Rates) -> dict[str, tuple[float | None, int]]:
    configs = {c for (_, _, c) in rates}
    return {c[1:]: _mean_delta(rates, "full", c)
            for c in sorted(configs) if c.startswith("-")}


def config_means(rates: Rates) -> dict[str, float]:
    acc: dict[str, list[float]] = defaultdict(list)
    for (_, _, config), r in rates.items():
        acc[config].append(r["rate"])
    return {c: sum(v) / len(v) for c, v in acc.items()}


def regressions(curr: Rates, prev: Rates, trials: int,
                config: str = "full") -> list[tuple[str, str, float, float]]:
    """Checks whose `config` rate fell by at least one trial's worth since `prev`."""
    step = 1.0 / max(1, trials)
    out = []
    for (scen, check, cfg), r in sorted(curr.items()):
        if cfg != config:
            continue
        p = prev.get((scen, check, cfg))
        if p is not None and p["rate"] - r["rate"] >= step - 1e-9:
            out.append((scen, check, p["rate"], r["rate"]))
    return out


def _fmt(v) -> str:
    return "  -  " if v is None else f"{v:+.2f}"


def render(run: dict, rates: Rates, prev_rates: Rates | None = None) -> str:
    lines = []
    dirty = " (dirty)" if run.get("git_dirty") else ""
    lines.append(f"run {run['run_id']}  tier={run['tier']}  trials={run['trials']}  "
                 f"commit={run['git_commit']}{dirty}  cortex={run['model_id']}")
    lines.append("")
    configs = [c for c in run["configs"] if any(k[2] == c for k in rates)]
    by_check = _by_check(rates)
    w = max([len(f"{s} / {c}") for s, c in by_check] + [20])
    w = min(w, 72)
    lines.append(f"{'scenario / check':<{w}}" + "".join(f"{c:>14}" for c in configs))
    lines.append("-" * (w + 14 * len(configs)))
    for (scen, check), cfgs in sorted(by_check.items()):
        label = f"{scen} / {check}"
        if len(label) > w:
            label = label[: w - 1] + "…"
        row = f"{label:<{w}}"
        for c in configs:
            r = rates.get((scen, check, c))
            cell = "" if r is None else f"{r['rate']:.2f}" + ("!" if r["errors"] else "")
            row += f"{cell:>14}"
        lines.append(row)
    lines.append("")
    means = config_means(rates)
    lines.append("mean pass rate: " + "  ".join(f"{c}={means[c]:.2f}" for c in configs if c in means))
    mv, n = mind_value(rates)
    if n:
        lines.append(f"mind value (full - bare_llm): {_fmt(mv)} over {n} shared checks")
    for organ, (v, n) in organ_value(rates).items():
        lines.append(f"organ value {organ:<14} {_fmt(v)} over {n} checks")
    if any(r["errors"] for r in rates.values()):
        lines.append("! = at least one trial errored (see results detail)")
    if prev_rates is not None:
        regs = regressions(rates, prev_rates, run["trials"])
        lines.append("")
        if regs:
            lines.append(f"REGRESSIONS vs previous comparable run ({len(regs)}):")
            for scen, check, p, c in regs:
                lines.append(f"  {scen} / {check}: {p:.2f} -> {c:.2f}")
        else:
            lines.append("no regressions vs previous comparable run")
    return "\n".join(lines)
