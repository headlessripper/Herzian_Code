"""Judging what a model returned (spec §3.4, the last stage of orchestration): every routed result is scored
for quality, confidence, cost and suitability before it is used, and the score goes back to the router, so
the backend that does a role well is the one chosen next time.

The judges are deterministic and cheap. They check what can be checked without another model: the shape of
the output (JSON that parses, vectors of the right width), whether it stays grounded in its input (a summary
that names what the log names, findings that point at files in the diff), and whether it is usable at all
(empty, truncated, echoing the prompt, leaking template tokens).
"""
from __future__ import annotations

import math
import re
from dataclasses import asdict, dataclass

from Core.config import setting

COST_PER_KCHAR = setting("HERZIAN_COST_PER_KCHAR", "in-process:0,cpu:0.05,gpu:0.2,remote:1",
                         "Relative cost of 1,000 characters through a backend, by where it runs (where:cost, comma-separated).")
SLOW_MS = setting("HERZIAN_EVAL_SLOW_MS", 20000.0, "A routed call slower than this counts as unsuitable for interactive use.")

_WORD = re.compile(r"[A-Za-z_][A-Za-z0-9_./-]{3,}")


@dataclass
class Verdict:
    quality: float        # 0..1: is the output right and usable
    confidence: float     # 0..1: how much the judge could check
    cost: float           # relative units (characters in and out, weighted by where it ran)
    suitability: float    # 0..1: quality, discounted when slow or costly
    notes: str = ""

    def to_dict(self) -> dict:
        return {k: (round(v, 3) if isinstance(v, float) else v) for k, v in asdict(self).items()}


def cost_of(where: str, chars: int) -> float:
    table = {}
    for part in str(COST_PER_KCHAR).split(","):
        k, _, v = part.partition(":")
        try:
            table[k.strip()] = float(v)
        except ValueError:
            continue
    return table.get(where, 1.0) * chars / 1000.0


def _terms(text: str, n: int = 40) -> set[str]:
    seen: dict[str, int] = {}
    for w in _WORD.findall(text or ""):
        seen[w.lower()] = seen.get(w.lower(), 0) + 1
    return {w for w, _ in sorted(seen.items(), key=lambda kv: -kv[1])[:n]}


def _text(request) -> str:
    if isinstance(request, str):
        return request
    if isinstance(request, dict):
        return str(request.get("text") or request.get("diff") or request.get("question") or "")
    return ""


def _degenerate(out: str) -> str:
    from ..instruments.templates import leaked
    if not out or not out.strip():
        return "empty"
    if leaked(out):
        return "template tokens in the reply"
    lines = [l.strip() for l in out.splitlines() if l.strip()]
    if len(lines) >= 4 and len(set(lines)) <= len(lines) // 3:
        return "repeats itself"
    return ""


# ---- per-role judges: (quality, confidence, notes) ------------------------------------------------------------------
def _judge_summarize(request, out) -> tuple[float, float, str]:
    bad = _degenerate(out if isinstance(out, str) else "")
    if bad:
        return 0.0, 0.9, bad
    src = _text(request)
    if src and len(out) >= len(src):
        return 0.2, 0.8, "not shorter than what it summarizes"
    want = _terms(src)
    if not want:
        return 0.6, 0.3, "nothing to check coverage against"
    got = _terms(out, 400)
    cover = len(want & got) / len(want)
    invented = [w for w in _terms(out, 60) if w not in _terms(src, 4000) and ("/" in w or "." in w)]
    q = min(1.0, 0.35 + cover * 1.3) - 0.15 * min(3, len(invented))
    return max(0.0, q), 0.6, f"covers {cover:.0%} of the log's main terms" + (f"; names {invented[:2]} not in the log" if invented else "")


def _judge_review(request, out) -> tuple[float, float, str]:
    from ..core.internal import first_json
    if isinstance(out, list):            # already parsed findings
        items = out
    else:
        data = first_json(out or "")
        items = data.get("findings") if isinstance(data, dict) else None
        if not isinstance(items, list):
            return 0.0, 0.9, "no findings JSON"
    diff = _text(request)
    files = set(re.findall(r"^\+\+\+ b/(\S+)", diff, re.M)) | set(re.findall(r"^diff --git a/(\S+)", diff, re.M))
    if not items:
        return 0.7, 0.4, "no findings (cannot check a clean bill)"
    pointed = [f for f in items if isinstance(f, dict)]
    known = [f for f in pointed if not files or str(f.get("file", "")) in files]
    q = 0.4 + 0.6 * (len(known) / max(1, len(pointed)))
    return q, 0.6, f"{len(known)}/{len(pointed)} findings point at files in the diff"


def _judge_extract(request, out) -> tuple[float, float, str]:
    from ..core.internal import first_json
    data = out if isinstance(out, dict) else first_json(out or "")
    if not isinstance(data, dict):
        return 0.0, 0.9, "no JSON object"
    schema = (request or {}).get("schema") if isinstance(request, dict) else None
    want = set(((schema or {}).get("properties") or schema or {}).keys()) if isinstance(schema, dict) else set()
    if not want:
        return 0.7, 0.4, "valid JSON"
    have = want & set(data)
    filled = [k for k in have if data[k] not in (None, "", [], {})]
    return 0.3 + 0.4 * len(have) / len(want) + 0.3 * len(filled) / len(want), 0.7, f"{len(have)}/{len(want)} fields"


def _judge_embed(request, out) -> tuple[float, float, str]:
    vecs = out[0] if isinstance(out, tuple) else out
    n = len((request or {}).get("texts") or []) if isinstance(request, dict) else 0
    if not isinstance(vecs, list) or not vecs:
        return 0.0, 0.9, "no vectors"
    widths = {len(v) for v in vecs}
    if len(widths) != 1:
        return 0.0, 0.9, "vectors of different widths"
    if n and len(vecs) != n:
        return 0.0, 0.9, f"{len(vecs)} vectors for {n} texts"
    if any((not math.isfinite(x)) for v in vecs for x in v) or any(not any(v) for v in vecs):
        return 0.1, 0.9, "zero or non-finite vectors"
    return 0.9, 0.6, f"{len(vecs)} vectors of width {widths.pop()}"


def _judge_text(request, out) -> tuple[float, float, str]:
    bad = _degenerate(out if isinstance(out, str) else "")
    if bad:
        return 0.0, 0.9, bad
    q = _text(request).strip()
    if q and out.strip().lower() == q.lower():
        return 0.1, 0.8, "echoes the request"
    return 0.7, 0.3, "a non-empty answer"


JUDGES = {"summarize": _judge_summarize, "review": _judge_review, "extract": _judge_extract,
          "embed_code": _judge_embed, "reason": _judge_text, "describe_image": _judge_text}


def judge(role: str, request, out, where: str = "in-process", ms: float = 0.0) -> Verdict:
    fn = JUDGES.get(role, _judge_text)
    try:
        quality, confidence, notes = fn(request, out)
    except Exception as e:                      # a judge that breaks says nothing, it does not fail the call
        quality, confidence, notes = 0.5, 0.0, f"judge failed: {e}"
    chars = len(_text(request)) + len(out if isinstance(out, str) else str(out)[:20000])
    cost = cost_of(where, chars)
    suit = quality * (0.6 if ms > float(SLOW_MS) else 1.0) / (1.0 + 0.1 * cost)
    return Verdict(max(0.0, min(1.0, quality)), confidence, cost, max(0.0, min(1.0, suit)), notes)
