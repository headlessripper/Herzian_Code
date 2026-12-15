"""The interaction router: is a message chat, a look into the project, a plan, or work?

    chat         talk: greetings, opinions, general questions. No tools, no job.
    investigate  read the project to answer (explain, find, diagnose, review). Read-only tools, no job.
    plan         design an approach before changing anything. Read-only tools, no job.
    execute      change the project. Starts a job (tools, journal, verification).

Two judges, both cheap and local:
  rules    patterns over the message and the previous reply (instant, no model);
  needle   Needle 3 (Cactus, 29 MB) embeddings, nearest labelled examples in router_data.jsonl.
Strong rules win; otherwise the embedding vote decides when it is clear enough; otherwise the
rules' best guess. The router is stateful (`state`): what the session did last (a job that paused or failed, an
offer the model made, attachments with the message) changes what a short follow-up means: "still broken",
"try again", "same error" after work is more work, never small talk. A wrong "investigate" costs little (the model can call start_job); a wrong
"execute" costs a job, so ties never go to execute.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import threading
from dataclasses import dataclass
from pathlib import Path

from Core.config import setting

ROUTER = setting("HERZIAN_ROUTER", "auto",
                 "Chat-vs-work router: auto (rules + Needle 3 embeddings), rules, or off (every message starts a job).")
ROUTER_RULE_STRONG = setting("HERZIAN_ROUTER_RULE_STRONG", 0.8, "Rule strength at or above which the rules decide alone.")
ROUTER_MIN_MARGIN = setting("HERZIAN_ROUTER_MIN_MARGIN", 0.15,
                            "Least lead of the embedding vote's winner over the runner-up for it to decide.")
ROUTER_K = setting("HERZIAN_ROUTER_K", 7, "Nearest labelled examples the embedding vote uses.")
ROUTER_CHARS = setting("HERZIAN_ROUTER_CHARS", 600, "Characters of the message (and the previous reply) the router reads.")
NEEDLE_WEIGHTS = setting("HERZIAN_NEEDLE_WEIGHTS", "", "Needle 3 .cact weights file ('' = Cactus's own download).")
NEEDLE_ROUTER_WEIGHTS = setting("HERZIAN_NEEDLE_ROUTER_WEIGHTS", "",
                                "A Needle 3 .cact fine-tuned to route (herzian/models/needle_tune.py); '' = not used.")
NEEDLE_ROUTER_MIN_CONF = setting("HERZIAN_NEEDLE_ROUTER_MIN_CONF", 0.6, "Least confidence of the tuned Needle router for it to decide.")

MODES = ("chat", "investigate", "plan", "execute")
DATA = Path(__file__).with_name("router_data.jsonl")


@dataclass
class Route:
    mode: str
    confidence: float
    source: str          # rules | needle | default | off
    reason: str = ""

    def to_dict(self) -> dict:
        return {"mode": self.mode, "confidence": round(self.confidence, 3), "source": self.source, "reason": self.reason}


# ---- rules -----------------------------------------------------------------------------------
_LEAD = r"^(?:(?:please|pls|now|ok(?:ay)?|alright|so|and|then|also|hey|alpha|can you|could you|would you|will you|" \
        r"go ahead and|let'?s|lets|i want you to|i need you to|you should|just)[\s,]+)*"
_EXEC = (r"fix|implement|add|create|build|write|make|change|update|refactor|rename|delete|remove|move|install|run|"
         r"set ?up|migrate|convert|generate|edit|replace|commit|deploy|upgrade|bump|format|patch|apply|start|wire|"
         r"hook up|port|rewrite|clean ?up|optimi[sz]e|speed up|translate|push|merge|revert|undo|restore|scaffold|"
         r"initiali[sz]e|configure|enable|disable|turn (?:on|off)|code|finish|complete|continue|resume|"
         r"do (?:it|that|this|so|the (?:fix|change|work|rest))")
_PLAN = re.compile(r"^(?:plan|design|propose|outline|sketch|draft|architect)\b|\bhow (?:should|would|could) (?:we|i|you)\b|"
                   r"\b(?:best|right) (?:approach|way) to\b|\bwhat would it take\b|\bbefore (?:you|we) (?:code|change|implement|touch)|"
                   r"\bwrite up a design\b|\bdesign (?:doc|for)\b|\bstep[- ]by[- ]step plan\b|\bthink (?:it )?through\b|\bimplementation plan\b|\bmake a plan\b|\bplan (?:out|for)\b", re.I)
_INVEST = re.compile(r"^(?:explain|why|where|find|show|trace|debug|diagnose|review|audit|summari[sz]e|list|check|compare|read|"
                     r"look (?:at|into)|inspect|which|is there|are there|what(?:'s| is) (?:wrong|causing|broken)|what changed|"
                     r"how many|how does|how do|what does|what do|when does|who calls|tell me what)\b", re.I)
_CAMEL = re.compile(r"\b[A-Z][a-z]+[A-Z]\w+\b|\b[a-z]+[A-Z]\w+\b|\w+\(\)")          # case matters: WorldModel, runTests, foo()
_PROJECT = re.compile(r"`[^`]+`|\b[\w/.-]+\.(?:py|ts|tsx|js|json|ya?ml|md|toml|rs|go|java|cs|cpp|h)\b|\b[a-z]+_[a-z_]+\b|"
                      r"\b(?:this|the|our|my) (?:project|repo|repository|codebase|code|app|tests?|error|"
                      r"function|file|class|module|bug|backend|frontend|ui|build|branch|commit|change|session|flow|logs?|spec|readme)\b|"
                      r"\bline \d+\b|\bin (?:this|the) repo\b|\bthis error\b|\bimplementation\b|\btests? (?:fail|pass)", re.I)
_PROJECT_WORDS = re.compile(r"\b(?:tests?|fail\w*|error|bug|build|crash\w*|broke\w*|implementation|code|file|function)\b", re.I)
_GREET = re.compile(r"^(?:hi|hello|hey|yo|good (?:morning|evening|afternoon)|thanks?|thank you|thx|cheers|nice|cool|great|"
                    r"awesome|ok(?:ay)?|got it|lol|bye|see you)\b[\s\w,!.']{0,30}$", re.I)
_YES = re.compile(r"^(?:yes|yeah|yep|sure|ok(?:ay)?|do it|go ahead|go for it|please do|sounds good|ship it|let'?s do it|"
                  r"proceed|approved?|lgtm)\b", re.I)
_NO = re.compile(r"^(?:no|nope|not yet|wait|hold on|don'?t|stop)\b", re.I)
_OFFER = re.compile(r"\b(?:want me to|shall i|should i|do you want|would you like me to|ready to|apply it\?|go ahead\?)", re.I)
_MORE = re.compile(r"^(?:continue|keep going|carry on|go on|more|and)\b", re.I)
_WORKED = re.compile(r"\b(?:changed|edited|wrote|added|fixed|implemented|fail(?:s|ed|ing)?|tests?)\b", re.I)
_RETRY = re.compile(r"^(?:(?:it'?s |that'?s |this is )?still (?:broken|failing|not working|wrong|there|the same)|"
                    r"(?:it |that |this )?(?:does ?n[o']?t|did ?n[o']?t|is ?n[o']?t|won'?t) work(?:ing)?|try again|again|same (?:error|problem|issue)|"
                    r"(?:it |that )?(?:fails|failed|crashe[sd]|broke)|nope,? (?:still|it)|not fixed|keep trying|fix it)\b", re.I)
_LETS_TALK = re.compile(r"^(?:let'?s (?:discuss|talk|chat|think|brainstorm)|brainstorm)\b", re.I)
_OPINION = re.compile(r"\bwhat do you think\b|\bthoughts\?|\byour (?:opinion|take|view)\b|\bwhich is better\b|\bor\b.*\bbetter\b", re.I)


def rules(text: str, prev: str = "", state: dict | None = None) -> Route:
    t = " ".join(text.strip().split())[:int(ROUTER_CHARS)]
    p = " ".join((prev or "").split())[-int(ROUTER_CHARS):]
    st = state or {}
    if not t:
        return Route("chat", 0.9, "rules", "empty")
    worked = st.get("lastMode") == "execute" or st.get("worked")
    if worked and _RETRY.match(t):
        return Route("execute", 0.9, "rules", "the work is not done yet")
    if worked and st.get("status") in ("idle", "failed", "review") and _MORE.match(t):
        return Route("execute", 0.9, "rules", "continue the paused work")
    project = bool(_PROJECT.search(t) or _CAMEL.search(t))
    if _NO.match(t):
        return Route("chat", 0.85, "rules", "declined")
    if _YES.match(t):
        rest = _YES.sub("", t, count=1).strip(" ,.!")
        if rest and re.match(rf"{_LEAD}(?:{_EXEC})\b", rest, re.I):
            return Route("execute", 0.9, "rules", "yes + work verb")
        if p and _OFFER.search(p):
            return Route("execute", 0.9, "rules", "accepted an offer")
    if _MORE.match(t) and p:
        return Route("execute", 0.8, "rules", "continue the work") if _WORKED.search(p) else \
            Route("investigate", 0.8, "rules", "continue the explanation")
    if _GREET.match(t) and len(t) < 40:
        return Route("chat", 0.9, "rules", "greeting or thanks")
    if _LETS_TALK.match(t):
        return Route("chat", 0.85, "rules", "wants to discuss")
    if _OPINION.search(t) and not _PLAN.search(t):
        return Route("chat", 0.85, "rules", "asks an opinion")
    if _PLAN.search(t):
        return Route("plan", 0.85, "rules", "asks for a plan or approach")
    m = re.match(rf"{_LEAD}({_EXEC})\b", t, re.I)
    if m:
        verb = m.group(1).lower()
        if verb in ("continue", "resume") and not _WORKED.search(p):
            return Route("investigate", 0.6, "rules", "continue")
        return Route("execute", 0.9, "rules", f"starts with '{verb}'")
    if re.match(r"^(?:help me understand|tell me about|what(?:'s| is| are)\b(?! wrong| causing| broken))", t, re.I) and not project:
        return Route("chat", 0.8, "rules", "general question")
    if _INVEST.match(t):
        pointed = bool(re.match(r"^(?:debug|diagnose|review|trace|find|audit)\b", t, re.I) or
                       (re.match(r"^(?:why|where)\b", t, re.I) and _PROJECT_WORDS.search(t + " " + p)))
        return Route("investigate" if project or pointed else "chat",
                     0.8 if project or pointed else 0.55, "rules", "question about " + ("the project" if project or pointed else "a topic"))
    if t.endswith("?"):
        return Route("investigate" if project else "chat", 0.5, "rules", "a question")
    return Route("investigate" if project else "chat", 0.35, "rules", "no clear signal")


# ---- Needle 3 embeddings ---------------------------------------------------------------------
def examples() -> list[dict]:
    out = []
    for line in DATA.read_text(encoding="utf-8").splitlines():
        if line.strip():
            out.append(json.loads(line))
    return out


def _shown(text: str, prev: str = "") -> str:
    t = " ".join(text.split())[:int(ROUTER_CHARS)]
    return (f"Earlier reply: {' '.join(prev.split())[-200:]}\nMessage: {t}") if prev else t


class NeedleEmbedder:
    """Needle 3 through Cactus, loaded once, in-process, CPU. Telemetry off."""

    def __init__(self, weights: str = ""):
        from ..models.bundled import use_bundled_cactus
        use_bundled_cactus()                            # the installer's engine and weights: nothing is downloaded
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        import cactus                                   # cactus-compute (bundled)
        self._lock = threading.Lock()
        self.agent = cactus.Cactus(tools=[], weights=weights or NEEDLE_WEIGHTS or None, stateless=True)
        self.model_id = "needle3" + (":" + os.path.basename(weights or NEEDLE_WEIGHTS) if (weights or NEEDLE_WEIGHTS) else "")

    def embed(self, text: str) -> list[float]:
        with self._lock:
            return list(self.agent.embed(text))

    def close(self) -> None:
        try:
            self.agent.close()
        except Exception:
            pass


class EmbeddingVote:
    """Weighted nearest-neighbour vote over the labelled examples' embeddings (cached on disk)."""

    def __init__(self, embedder, cache_dir: str | None = None, data: list[dict] | None = None):
        import numpy as np
        self.np = np
        self.embedder = embedder
        self.data = data if data is not None else examples()
        self.labels = [d["mode"] for d in self.data]
        key = hashlib.sha256((getattr(embedder, "model_id", "?") + json.dumps(self.data, sort_keys=True)).encode()).hexdigest()[:16]
        path = os.path.join(cache_dir, f"router_{key}.npy") if cache_dir else None
        vecs = None
        if path and os.path.exists(path):
            try:
                vecs = np.load(path)
            except (OSError, ValueError):
                vecs = None
        if vecs is None or len(vecs) != len(self.data):
            vecs = np.array([self._unit(embedder.embed(_shown(d["text"], d.get("prev", "")))) for d in self.data])
            if path:
                os.makedirs(cache_dir, exist_ok=True)
                np.save(path, vecs)
        self.vecs = vecs

    def _unit(self, v):
        a = self.np.asarray(v, dtype="float32")
        n = float(self.np.linalg.norm(a)) or 1.0
        return a / n

    def vote(self, text: str, prev: str = "", skip: int | None = None) -> tuple[str, float, dict]:
        q = self._unit(self.embedder.embed(_shown(text, prev)))
        sims = self.vecs @ q
        if skip is not None:
            sims[skip] = -9.0
        idx = self.np.argsort(-sims)[:int(ROUTER_K)]
        score = {m: 0.0 for m in MODES}
        for i in idx:
            score[self.labels[i]] += max(0.0, float(sims[i])) ** 2
        total = sum(score.values()) or 1.0
        share = {m: s / total for m, s in score.items()}
        ranked = sorted(share.items(), key=lambda kv: -kv[1])
        return ranked[0][0], ranked[0][1] - ranked[1][1], share


class NeedleClassifier:
    """The fine-tuned Needle 3 routing as a tool call: four route tools, one call back."""

    def __init__(self, weights: str):
        os.environ["CACTUS_TELEMETRY"] = "0"
        import cactus
        from ..models.needle_tune import ROUTE_TOOLS
        self._lock = threading.Lock()
        tools = [{"type": "function", "function": t} for t in ROUTE_TOOLS]
        self.agent = cactus.Cactus(tools=tools, weights=weights, stateless=True)

    def classify(self, text: str, prev: str = "") -> tuple[str, float]:
        from ..models.needle_tune import query_text
        with self._lock:
            r = self.agent.complete(query_text(" ".join(text.split())[:int(ROUTER_CHARS)], prev), max_new_tokens=48)
        calls = r.get("function_calls") or []
        name = calls[0].get("name") if calls else ""
        conf = r.get("confidence")
        return (name if name in MODES else "", 0.7 if conf is None else float(conf))   # local tunes have no confidence head


class Router:
    """rules first; then the tuned Needle classifier (when configured), then the embedding vote. Never raises."""

    def __init__(self, mode: str | None = None, cache_dir: str | None = None, embedder=None):
        self.mode = (mode or ROUTER).lower()
        self.cache_dir = cache_dir
        self._vote: EmbeddingVote | None = None
        self._embedder = embedder
        self._tried = False
        self._lock = threading.Lock()
        self.error = ""
        self._clf: NeedleClassifier | None = None

    def warm(self) -> None:
        """Load Needle 3 and the example embeddings (seconds the first time); safe to call in a thread."""
        if self.mode == "auto" and NEEDLE_ROUTER_WEIGHTS:
            try:
                self._clf = NeedleClassifier(NEEDLE_ROUTER_WEIGHTS)
            except Exception as e:
                self.error = f"tuned router: {type(e).__name__}: {e}"
        if self._voter() is None and self.mode == "auto":
            import logging
            logging.getLogger("alpha.code.router").warning("Needle 3 did not load; routing by rules only: %s", self.error)

    def state(self) -> dict:
        """What the chat-vs-work router is running on, for the status page and the logs."""
        v = self._vote
        return {"mode": self.mode, "ready": v is not None, "embedder": getattr(getattr(v, "embedder", None), "model_id", "") if v else "",
                "examples": len(v.data) if v else 0, "tuned": self._clf is not None, "error": self.error}

    def _voter(self) -> EmbeddingVote | None:
        if self.mode != "auto":
            return None
        with self._lock:
            if self._vote is None and not self._tried:
                self._tried = True
                try:
                    self._vote = EmbeddingVote(self._embedder or NeedleEmbedder(), self.cache_dir)
                except Exception as e:                # a broken install: rules only, and the status says why
                    self.error = f"{type(e).__name__}: {e}"
            return self._vote

    def route(self, text: str, prev: str = "", state: dict | None = None) -> Route:
        if self.mode == "off":
            return Route("execute", 1.0, "off", "router off")
        r = rules(text, prev, state)
        if r.confidence >= float(ROUTER_RULE_STRONG):
            return r
        clf = self._clf
        if clf is not None:
            try:
                mode, conf = clf.classify(text, prev)
                if mode and conf >= float(NEEDLE_ROUTER_MIN_CONF):
                    if mode == "execute" and r.mode != "execute" and conf < 0.85:
                        return Route("investigate", conf, "needle-tuned", "leans to work; looking first")
                    return Route(mode, conf, "needle-tuned", "fine-tuned Needle 3")
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"
        v = self._vote                    # only once warm() has loaded it: a message never waits on Needle's boot
        if v is not None:
            try:
                mode, margin, share = v.vote(text, prev)
                if margin >= float(ROUTER_MIN_MARGIN):
                    if mode == "execute" and r.mode != "execute" and margin < 2 * float(ROUTER_MIN_MARGIN):
                        return Route("investigate", margin, "needle", "leans to work; looking first")
                    return Route(mode, min(1.0, 0.5 + margin), "needle", f"nearest examples ({share[mode]:.2f})")
            except Exception as e:
                self.error = f"{type(e).__name__}: {e}"
        return r
