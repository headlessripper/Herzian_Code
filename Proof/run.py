"""Play the trials, keep every transcript, write the verdict.

Every (claim, trial, contestant) lives in its own throwaway state directory;
the live state/ is never read or written. Rows are appended to the evidence
file as they finish, so a run that stops can be resumed where it stopped."""
from __future__ import annotations

import datetime as _dt
import json
import logging
import os
import shutil
import subprocess
import tempfile
import time
import urllib.request

from Core.config import setting

from .claims import CLAIMS, Trial
from .contestants import CONTESTANTS
from .stats import compare, wilson

log = logging.getLogger(__name__)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EVIDENCE_DIR = os.path.join(ROOT, "Proof", "evidence")
PROOF_MD = os.path.join(ROOT, "PROOF.md")
ALPHA_P = setting("ALPHA_PROOF_ALPHA", 0.05, "Significance level a claim must beat to count as proven.")
SEED_BASE = setting("ALPHA_PROOF_SEED_BASE", 1000, "First trial seed (trial t uses SEED_BASE + t).")

_ENV_KEYS = ("ALPHA_STATE_DIR", "ALPHA_LIBRARY_DIR", "ALPHA_LOOKUP_FIXTURE", "ALPHA_IDENTITY_SEED")


class CortexDown(RuntimeError):
    pass


def cortex_ok(timeout: float = 5.0) -> bool:
    try:
        from Language_Drive.LLMRunner.remote import BACKEND, URL
        if BACKEND != "remote":
            from Language_Drive.LLMRunner.config import find_model
            return bool(find_model(None))
        with urllib.request.urlopen(URL.rstrip("/") + "/health", timeout=timeout) as r:
            return r.status == 200
    except Exception:
        return False


def cortex_id() -> str:
    try:
        from Core import Alpha
        return str(getattr(Alpha.get_local_llm(), "model_id", "unknown"))
    except Exception:
        return "unknown"


def _seed(seed: int) -> None:
    try:
        from Core import Alpha
        llm = Alpha.get_local_llm()
        if hasattr(llm, "set_seed"):
            llm.set_seed(seed)
    except Exception as e:
        log.error("cortex seeding failed: %s", e)


def commit() -> str:
    try:
        sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                             text=True, timeout=10).stdout.strip()
        dirty = subprocess.run(["git", "status", "--porcelain"], cwd=ROOT, capture_output=True,
                               text=True, timeout=10).stdout.strip()
        return sha + (" (dirty)" if dirty else "")
    except Exception:
        return "unknown"


def play(trial: Trial, contestant: str, factory=None, sandbox_root: str | None = None,
         keep: bool = False) -> dict:
    """Live one trial as one contestant. Never raises: a crash is an error row."""
    factory = factory or CONTESTANTS[contestant]
    prev = {k: os.environ.get(k) for k in _ENV_KEYS}
    sandbox = tempfile.mkdtemp(prefix=f"proof_{trial.claim}_{contestant}_{trial.seed}_", dir=sandbox_root)
    row = {"claim": trial.claim, "seed": trial.seed, "contestant": contestant, "expect": trial.expect,
           "forbid": trial.forbid, "transcript": [], "passed": None, "error": None}
    c = None
    t0 = time.time()
    try:
        lib = os.path.join(sandbox, "library")
        os.makedirs(lib)
        for name, text in trial.library.items():
            with open(os.path.join(lib, name), "w", encoding="utf-8", newline="\n") as f:
                f.write(text)
        fixture = os.path.join(sandbox, "web_fixture.json")
        with open(fixture, "w", encoding="utf-8") as f:
            json.dump({"pages": {}}, f)                 # a sandbox never reaches the network
        os.environ.update({"ALPHA_STATE_DIR": sandbox, "ALPHA_LIBRARY_DIR": lib,
                           "ALPHA_LOOKUP_FIXTURE": fixture, "ALPHA_IDENTITY_SEED": str(trial.seed)})
        _seed(trial.seed)
        c = factory(sandbox)
        for step in trial.steps:
            kind = step[0]
            if kind in ("say", "probe"):
                reply, recalled = c.turn(step[1])
                row["transcript"].append({"user": step[1], "reply": reply, "recalled": recalled})
                if not (reply or "").strip():
                    raise CortexDown("empty reply (cortex down?)")
                if kind == "probe":
                    row["passed"] = trial.judge(reply)
            elif kind == "session":
                c.new_session()
                row["transcript"].append({"event": "new conversation"})
            elif kind == "sleep":
                c.sleep()
                row["transcript"].append({"event": "sleep"})
            elif kind == "restart":
                c.restart()
                row["transcript"].append({"event": "restart"})
    except Exception as e:
        log.exception("trial %s/%s/%s failed", trial.claim, contestant, trial.seed)
        row["passed"], row["error"] = None, f"{type(e).__name__}: {e}"
    finally:
        if c is not None:
            try:
                c.close()
            except Exception:
                pass
        for k, v in prev.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        if keep:
            row["sandbox"] = sandbox
        else:
            shutil.rmtree(sandbox, ignore_errors=True)
    row["seconds"] = round(time.time() - t0, 1)
    return row


def read_rows(path: str) -> list[dict]:
    rows = []
    if os.path.isfile(path):
        with open(path, encoding="utf-8") as f:
            rows = [json.loads(line) for line in f if line.strip()]
    return rows


def run(claims: list[str], contestants: list[str], trials: int, evidence: str | None = None,
        progress=print, check_cortex=cortex_ok, factories: dict | None = None) -> str:
    """Play every missing (claim, trial, contestant) into `evidence` (a new
    file unless resuming). Returns the evidence path."""
    if check_cortex is not None and not check_cortex():
        raise CortexDown("the cortex is unreachable: start it with  python -m tools.cortex_server")
    os.makedirs(EVIDENCE_DIR, exist_ok=True)
    if evidence is None:
        evidence = os.path.join(EVIDENCE_DIR, _dt.datetime.now().strftime("run-%Y%m%d-%H%M.jsonl"))
    done = {(r["claim"], r["seed"], r["contestant"]) for r in read_rows(evidence)
            if r.get("error") is None and r.get("claim") != "_meta"}
    if not read_rows(evidence):
        with open(evidence, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps({"claim": "_meta", "commit": commit(), "cortex": cortex_id(),
                                "started": _dt.datetime.now().isoformat(timespec="seconds")}) + "\n")
    jobs = [(cl, SEED_BASE + t, co) for t in range(trials) for cl in claims for co in contestants
            if (cl, SEED_BASE + t, co) not in done]
    for i, (cl, seed, co) in enumerate(jobs, 1):
        if check_cortex is not None and not check_cortex():
            progress(f"stopped: the cortex went away ({i - 1}/{len(jobs)} done); resume with --resume {evidence}")
            break
        trial = CLAIMS[cl][0](seed)
        row = play(trial, co, factory=(factories or {}).get(co))
        with open(evidence, "a", encoding="utf-8", newline="\n") as f:
            f.write(json.dumps(row, ensure_ascii=False) + "\n")
        verdict = "ERROR " + row["error"] if row["error"] else ("pass" if row["passed"] else "fail")
        progress(f"[{i}/{len(jobs)}] {cl:<10} seed {seed} {co:<6} {verdict}  ({row['seconds']}s)")
    return evidence


# ---- the verdict ---------------------------------------------------------------
def summarize(rows: list[dict]) -> dict:
    meta = next((r for r in rows if r.get("claim") == "_meta"), {})
    rows = [r for r in rows if r.get("claim") != "_meta"]
    out = {"meta": meta, "claims": {}}
    for cl in [c for c in CLAIMS if any(r["claim"] == c for r in rows)]:
        by: dict[str, dict[int, bool]] = {}
        errors: dict[str, int] = {}
        for r in rows:
            if r["claim"] != cl:
                continue
            if r.get("error"):
                errors[r["contestant"]] = errors.get(r["contestant"], 0) + 1
            else:
                by.setdefault(r["contestant"], {})[r["seed"]] = bool(r["passed"])
        rates = {co: {"passed": sum(v.values()), "n": len(v), "ci": wilson(sum(v.values()), len(v)),
                      "errors": errors.get(co, 0)} for co, v in by.items()}
        vs = {}
        for other in ("bare", "rag"):
            if "alpha" in by and other in by:
                cmp = compare(by["alpha"], by[other])
                if cmp["only_a"] > cmp["only_b"] and cmp["p"] < ALPHA_P:
                    cmp["verdict"] = "PROVEN"
                elif cmp["only_b"] > cmp["only_a"] and cmp["p"] < ALPHA_P:
                    cmp["verdict"] = "WORSE"
                else:
                    cmp["verdict"] = "not proven"
                vs[other] = cmp
        out["claims"][cl] = {"rates": rates, "vs": vs}
    return out


def _pct(r: dict) -> str:
    if not r or not r["n"]:
        return "-"
    lo, hi = r["ci"]
    return f"{r['passed']}/{r['n']} ({100 * r['passed'] / r['n']:.0f}%, CI {100 * lo:.0f}-{100 * hi:.0f})"


def _example(rows: list[dict], claim: str, contestant: str) -> str:
    r = next((r for r in rows if r.get("claim") == claim and r.get("contestant") == contestant
              and not r.get("error")), None)
    if r is None:
        return "_no completed trial_"
    lines = []
    for t in r["transcript"]:
        if "event" in t:
            lines.append(f"    --- {t['event']} ---")
        else:
            lines.append(f"    user:  {t['user']}")
            lines.append(f"    {contestant}: {' '.join((t['reply'] or '').split())[:300]}")
    lines.append(f"    => expected \"{r['expect']}\"" + (f", not {r['forbid']}" if r["forbid"] else "")
                 + f": {'PASS' if r['passed'] else 'FAIL'}")
    return "\n".join(lines)


def render(evidence: str) -> str:
    rows = read_rows(evidence)
    s = summarize(rows)
    meta = s["meta"]
    names = ["alpha", "bare", "rag"]
    head = ["# Does Alpha prove itself?", "",
            f"Evidence: `{os.path.relpath(evidence, ROOT).replace(os.sep, '/')}` (every transcript)  ",
            f"Commit: `{meta.get('commit', '?')}`  Cortex: `{meta.get('cortex', '?')}`  "
            f"Started: {meta.get('started', '?')}", "",
            "All three contestants think with the same model and the same seed per trial. "
            "`bare` is the model with only the current conversation; `rag` adds a vector store of "
            "everything it was told and read (the standard memory add-on). Every answer is an invented "
            "word, checked by exact match. PROVEN = Alpha wins more paired trials, exact McNemar "
            f"p < {ALPHA_P}.", "",
            "| claim | " + " | ".join(names) + " | Alpha vs bare | Alpha vs rag |",
            "|---|" + "---|" * (len(names) + 2)]
    proven_bare = proven_rag = 0
    for cl, d in s["claims"].items():
        cells = [_pct(d["rates"].get(n)) for n in names]
        vs = []
        for other in ("bare", "rag"):
            v = d["vs"].get(other)
            vs.append("-" if v is None else f"**{v['verdict']}** (p={v['p']:.3g}, {v['only_a']}:{v['only_b']})")
            if v and v["verdict"] == "PROVEN":
                if other == "bare":
                    proven_bare += 1
                else:
                    proven_rag += 1
        head.append(f"| {CLAIMS[cl][1]} | " + " | ".join(cells) + " | " + " | ".join(vs) + " |")
    n = len(s["claims"])
    head += ["", f"**Verdict: Alpha beats the bare model on {proven_bare}/{n} claims and the "
                 f"model + vector store on {proven_rag}/{n}.**", ""]
    errs = {cl: {co: r["errors"] for co, r in d["rates"].items() if r["errors"]}
            for cl, d in s["claims"].items()}
    errs = {k: v for k, v in errs.items() if v}
    if errs:
        head += [f"Trials that errored (excluded): {errs}", ""]
    head += ["## One trial of each claim, as it happened", ""]
    for cl in s["claims"]:
        head += [f"### {cl}: {CLAIMS[cl][1]}", ""]
        for co in names:
            head += [f"**{co}**", "", _example(rows, cl, co), ""]
    head += ["## Reproduce", "", "```bash", "python -m tools.cortex_server",
             "python -m Proof run --trials 10", "```", ""]
    return "\n".join(head)


def write_report(evidence: str, path: str = PROOF_MD) -> str:
    text = render(evidence)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write(text)
    return path
