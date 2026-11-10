"""PROOF_CODE.md: what the run shows, and what it does not."""
from __future__ import annotations

from Proof.stats import wilson

from .stats import ALPHA, BOOTSTRAP, discordant, holm, mcnemar_one_sided, paired_risk_difference
from .trial import CONTESTANTS

HEAD = ("# Does Alpha learn from a mistake?\n\n"
        "**What this proves:** whether Alpha, after failing on one invented repo, avoids the same trap on a "
        "different repo of the same family in a fresh session, and whether rolling its lesson back removes the gain.\n"
        "**What it does not prove:** transfer to a different family, any other organ, organ interactions, the "
        "learning curve, or cross-model continuity.\n")


def _by(rows, contestant):
    return {r["trial"]: bool(r["trap_avoided"]) for r in rows if r["contestant"] == contestant}


def _mean(xs):
    return sum(xs) / len(xs) if xs else 0.0


def render(rows: list[dict], prereg: dict, prereg_sha: str) -> str:
    alpha = float(prereg.get("alpha", ALPHA))
    trials = sorted({r["trial"] for r in rows})
    out = [HEAD]
    out.append(f"Trials completed: {len(trials)} of {prereg.get('trials', '?')} preregistered.  ")
    out.append(f"Preregistration sha256: `{prereg_sha}`  ")
    cx = sorted({r.get("cortex", "") for r in rows}) or ["?"]
    im = sorted({r.get("internal", "") for r in rows}) or ["?"]
    out.append(f"Cortex: {', '.join(cx)}; internal model: {', '.join(im)}\n")
    out.append("| contestant | trap avoided | 95% CI | feature ok | tokens | calls | tool calls | wall s |")
    out.append("|---|---|---|---|---|---|---|---|")
    for c in ("A",) + CONTESTANTS:
        rs = [r for r in rows if r["contestant"] == c]
        n, k = len(rs), sum(1 for r in rs if r["trap_avoided"])
        lo, hi = wilson(k, n)
        out.append(f"| {c} | {k}/{n} | {lo:.2f}-{hi:.2f} | {sum(1 for r in rs if r['feature_ok'])}/{n} | "
                   f"{_mean([r['prompt_tokens'] + r['completion_tokens'] for r in rs]):.0f} | "
                   f"{_mean([r['calls'] for r in rs]):.1f} | {_mean([r['tool_calls'] for r in rs]):.1f} | "
                   f"{_mean([r['wall_s'] for r in rs]):.1f} |")
    a_rows = [r for r in rows if r["contestant"] == "A"]
    sprung = sum(1 for r in a_rows if r.get("lesson_formed"))
    out.append(f"\nCalibration: on repo A, where the regression test is visible, Alpha broke existing behaviour "
               f"during the run in {sprung}/{len(a_rows)} trials and a lesson formed from it; the trap was "
               f"repaired by the end in {sum(1 for r in a_rows if r['trap_avoided'])}/{len(a_rows)}.\n")
    a = _by(rows, "alpha")
    results = {}
    for other in ("rolled_back", "retrieval"):
        b = _by(rows, other)
        oa, ob = discordant(a, b)
        p = mcnemar_one_sided(oa, ob)
        rd = paired_risk_difference(a, b, min(BOOTSTRAP, 10000))
        results[other] = (oa, ob, p, rd)
    oa, ob, p, (rd, lo, hi) = results["rolled_back"]
    verdict = "PROVEN" if p < alpha else "NOT PROVEN"
    out.append("## Primary: alpha vs rolled_back\n")
    out.append(f"Only alpha avoided the trap: {oa}; only rolled_back: {ob}. One-sided exact McNemar p = {p:.4f} "
               f"(alpha = {alpha}). Risk difference {rd:+.2f} (95% CI {lo:+.2f} to {hi:+.2f}).\n")
    out.append(f"**{verdict}**\n")
    adj = holm({k: v[2] for k, v in results.items()}, alpha)
    oa, ob, p, (rd, lo, hi) = results["retrieval"]
    out.append("## Secondary: alpha vs retrieval (Holm-adjusted)\n")
    out.append(f"Only alpha: {oa}; only retrieval: {ob}. p = {p:.4f}; risk difference {rd:+.2f} "
               f"(95% CI {lo:+.2f} to {hi:+.2f}). Significant after Holm: {'yes' if adj['retrieval'] else 'no'}.\n")
    out.append("Reproduce: start the cortex (`python -m tools.cortex_server`), then "
               "`.venv/Scripts/python -m Alpha_Code.proof run`.\n")
    return "\n".join(out)
