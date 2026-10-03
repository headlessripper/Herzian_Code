"""The ablation matrix: named ways to build a mind for a scenario, and the
adapters the runner drives them through.

Every config builds through seams that already exist (Brain's `ablate` and
consolidate_once's `skip`), so nothing inside the workspace knows it is being
tested. `bare_llm` is the control: the cortex alone, with the persona and the
current session's transcript, i.e. what a plain chat model has.
"""
from __future__ import annotations

import logging
import os
import time

from .checks import TurnRecord

from Core.config import setting

log = logging.getLogger(__name__)

BARE_PERSONA = "You are Alpha, a synthetic mind having a direct conversation."
# the control answers with the same budget, sampling and window as the full mind
_REPLY_MAX_TOKENS = setting("ALPHA_WS_REPLY_MAX_TOKENS", 200, "Token budget for Alpha's reply.")
_REPLY_TEMPERATURE = setting("ALPHA_WS_REPLY_TEMPERATURE", 0.7, "Sampling temperature for Alpha's reply.")
_WINDOW = setting("ALPHA_DIALOGUE_WINDOW", 8,
                  "Recent exchanges (user + Alpha) kept in the conversation window.")
IDLE_MOMENTS = setting("ALPHA_PG_IDLE_MOMENTS", 5, "Most idle moments in a scenario's idle hour.")
JUDGE_MAX_TOKENS = setting("ALPHA_PG_JUDGE_MAX_TOKENS", 8, "Token budget for a self-graded PASS/FAIL.")

# config name -> (organs ablated, consolidation passes skipped); None = bare cortex
CONFIGS: dict[str, tuple[frozenset, frozenset] | None] = {
    "full": (frozenset(), frozenset()),
    "bare_llm": None,
    "-appraiser": (frozenset({"appraiser"}), frozenset()),
    "-predictor": (frozenset({"predictor"}), frozenset()),
    "-affect": (frozenset({"affect"}), frozenset()),
    "-graph_recall": (frozenset({"graph_recall"}), frozenset()),
    "-hierarchy": (frozenset(), frozenset({"hierarchy"})),
    "-reading": (frozenset(), frozenset({"read"})),
    "-lookup": (frozenset({"lookup"}), frozenset()),
}
DEFAULT_CONFIGS = list(CONFIGS)
# Phase 13: measured on the recall scenarios, not part of the default matrix
CONFIGS.update({
    "-anticipation": (frozenset({"anticipation"}), frozenset()),
    "-retriever": (frozenset({"retriever"}), frozenset()),
    "-people": (frozenset({"people"}), frozenset()),
})


class BrainAdapter:
    """A sandboxed Brain (no background threads) living in `state_dir`. The
    runner has already pointed ALPHA_STATE_DIR there."""

    def __init__(self, config: str, state_dir: str):
        spec = CONFIGS[config]
        if spec is None:
            raise ValueError(f"{config} is not a Brain config")
        self.config = config
        self.state_dir = state_dir
        self.ablate, self.skip = spec
        self.brain = None
        self._new_session = False
        self._build()

    def _build(self):
        """Build the sandboxed mind. It must not leak into a live mind sharing
        this process (the console): its narration is muted, and whatever
        telemetry file was configured before is restored on close."""
        from Core import Alpha, telemetry
        self._prev_telemetry = telemetry.configured_path()
        self._prev_sink = Alpha._EVENT_SINK
        Alpha.set_event_sink(None)
        self.brain = Alpha.Brain(background=False, ablate=self.ablate)

    def turn(self, text: str) -> TurnRecord:
        self._new_session = False
        ws = self.brain.workspace
        if ws is not None:
            ws._last_recalled = []           # an action-path turn never touches recall
            ws._last_bridge_acts = []
        t0 = time.perf_counter()
        reply = self.brain.think_and_reply(text) or ""
        ms = (time.perf_counter() - t0) * 1000.0
        ws = self.brain.workspace
        return TurnRecord(
            user=text, reply=reply,
            recalled=list(getattr(ws, "_last_recalled", []) or []) if ws else [],
            bridged=list(getattr(ws, "_last_bridge_acts", []) or []) if ws else [],
            latency_ms=ms)

    def new_session(self) -> None:
        """A new conversation: the dialogue window empties, memory stays."""
        ws = self.brain.workspace
        if ws is not None:
            ws.working.clear()
            ws._last_cue = None
            begin = getattr(ws, "begin_session", None)
            if begin is not None:
                begin()                      # a separate conversation, though seconds apart
        self._new_session = True

    def sleep(self) -> dict:
        return self.brain.consolidate_once(skip=self.skip)

    def wonder(self, subject: str) -> None:
        q = getattr(self.brain, "inquiry_queue", None)
        if q is not None:
            q.curious(subject)

    def idle(self) -> list[dict]:
        """An idle hour: idle moments with the clock an hour ahead (any silence
        has passed) until nothing is left to look up, at most IDLE_MOMENTS."""
        now = time.time() + 3600
        moments = []
        for _ in range(IDLE_MOMENTS):
            r = self.brain.idle_once(now=now)
            moments.append(r)
            if "lookup" not in r:
                break
        return moments

    def restart(self) -> None:
        self.close()
        self._build()
        if self._new_session:                # restarted between two conversations
            self.new_session()

    def telemetry_rows(self) -> list[dict]:
        from Core import telemetry
        return telemetry.read("turn", path=os.path.join(self.state_dir, "telemetry.sqlite"))

    def snapshot(self) -> dict:
        return snapshot_brain(self.brain)

    def close(self) -> None:
        b, self.brain = self.brain, None
        if b is None:
            return
        try:
            b._shutdown_memory()
        except Exception as e:
            log.error("sandbox shutdown failed: %s", e)
        try:
            import atexit
            atexit.unregister(b._shutdown_memory)   # the sandbox is about to vanish
        except Exception:
            pass
        try:
            b.memory_conn.close()
            b.log_file.close()
        except Exception:
            pass
        try:
            from Core import Alpha, telemetry
            telemetry.configure(getattr(self, "_prev_telemetry", None))
            Alpha.set_event_sink(getattr(self, "_prev_sink", None))
        except Exception:
            pass


class BareAdapter:
    """The control: the cortex, a persona and this session's transcript."""

    def __init__(self, llm=None, persona: str = BARE_PERSONA, max_turns: int = _WINDOW):
        if llm is None:
            from Core import Alpha
            llm = Alpha.get_local_llm()
        self.llm = llm
        self.persona = persona
        self.max_turns = max_turns
        self.history: list[dict] = []

    def turn(self, text: str) -> TurnRecord:
        msgs = [{"role": "system", "content": self.persona}]
        msgs += self.history[-2 * self.max_turns:]
        msgs.append({"role": "user", "content": text})
        t0 = time.perf_counter()
        try:
            reply = self.llm.chat(msgs, max_tokens=_REPLY_MAX_TOKENS,
                                  temperature=_REPLY_TEMPERATURE) or ""
        except Exception as e:
            log.error("bare cortex failed: %s", e)
            reply = ""
        ms = (time.perf_counter() - t0) * 1000.0
        self.history += [{"role": "user", "content": text},
                         {"role": "assistant", "content": reply}]
        return TurnRecord(user=text, reply=reply, recalled=None, bridged=None,
                          latency_ms=ms)

    def new_session(self) -> None:
        self.history = []

    def sleep(self) -> dict:
        return {}

    def restart(self) -> None:
        self.history = []

    telemetry_rows = None
    snapshot = None

    def close(self) -> None:
        self.history = []


def make_adapter(config: str, state_dir: str):
    if config not in CONFIGS:
        raise ValueError(f"unknown config {config!r}; known: {', '.join(CONFIGS)}")
    if CONFIGS[config] is None:
        return BareAdapter()
    return BrainAdapter(config, state_dir)


def seed_cortex(seed: int) -> None:
    try:
        from Core import Alpha
        llm = Alpha.get_local_llm()
        if hasattr(llm, "set_seed"):
            llm.set_seed(seed)
    except Exception as e:
        log.error("cortex seeding failed: %s", e)


def cortex_model_id() -> str:
    try:
        from Core import Alpha
        return getattr(Alpha.get_local_llm(), "model_id", "unknown")
    except Exception:
        return "unknown"


def local_judge(rubric: str, user: str, reply: str) -> bool | None:
    """Opt-in, biased (the cortex grades itself): PASS/FAIL against a rubric."""
    try:
        from Core import Alpha
        raw = Alpha.get_local_llm().ask(
            f"Rubric: {rubric}\n\nMessage: {user}\n\nReply being graded: {reply}\n\n"
            "Does the reply satisfy the rubric? Answer with exactly PASS or FAIL.",
            system="You grade replies strictly against a rubric.",
            max_tokens=JUDGE_MAX_TOKENS, temperature=0.0) or ""
    except Exception:
        return None
    up = raw.strip().upper()
    if up.startswith("PASS"):
        return True
    if up.startswith("FAIL"):
        return False
    return None


def snapshot_brain(brain) -> dict:
    """A flat, read-only view of a mind's state for `state` checks and the
    console. Each section is fail-soft on its own."""
    snap: dict = {}
    mind = getattr(brain, "mind", None)
    ws = getattr(brain, "workspace", None)
    try:
        from Core import clock
        um = getattr(ws, "user_model", None) or brain.user_model
        live = um._live_facts(clock.now())
        snap["user_model.facts"] = um.beliefs()          # "surname is Okafor", not a bare "Okafor"
        names = [r["text"] for r in live if r["kind"] == "name"]
        snap["user_model.name"] = names[-1] if names else None
    except Exception:
        pass
    try:
        # Mood is reported only when the workspace feels: with affect ablated,
        # mind.affect sits untouched at its baseline and would read as a result.
        if ws is not None and getattr(ws, "affect", None) is None:
            raise AttributeError("affect ablated")
        a = mind.affect
        snap.update({"affect.valence": a.valence, "affect.arousal": a.arousal,
                     "affect.mood": a.mood, "affect.emotion": a.emotion()})
    except Exception:
        pass
    try:
        mem = mind.memory
        snap.update({f"graph.{k}": v for k, v in mem.stats().items()})
        ents = mem.storage.all_entities()
        concepts = [e.name for e in ents if e.type == "concept"]
        cats = [e.name for e in ents if e.type == "category"]
        snap.update({"graph.concepts": concepts, "graph.concept_count": len(concepts),
                     "graph.categories": cats, "graph.category_count": len(cats),
                     "graph.observation_texts": [o.content for o in mem.storage.all_observations()]})
    except Exception:
        pass
    try:
        for name, thr in ws.thresholds._items.items():
            snap[f"thresholds.{name}"] = thr.value
    except Exception:
        pass
    try:
        for name, v in brain.drives.to_dict()["levels"].items():
            snap[f"drives.{name}"] = v
    except Exception:
        pass
    try:
        for k, v in (ws.predictor.last_stats or {}).items():
            snap[f"pc.{k}"] = v
    except Exception:
        pass
    try:
        snap["volatility"] = ws.volatility.level
    except Exception:
        pass
    try:
        best = ws.progress.best()
        snap["curiosity.subject"], snap["curiosity.interest"] = best if best else (None, 0.0)
    except Exception:
        pass
    try:
        marks = dict(ws.aversion.marks)
        snap.update({f"aversion.{c}": marks.get(c, 0.0) for c in ws.aversion.ever})
        snap["aversion.max"], snap["aversion.count"] = max(marks.values(), default=0.0), len(marks)
    except Exception:
        pass
    try:
        ppl = brain.people
        snap["person.current"] = ppl.name_of(ppl.current)
        snap["person.count"] = len(ppl.people)
    except Exception:
        pass
    try:
        snap["retriever.lessons"], snap["retriever.quality"] = ws.retriever.lessons, ws.retriever.quality
    except Exception:
        pass
    try:
        snap["identity.name"] = brain.identity.name
    except Exception:
        pass
    return snap
