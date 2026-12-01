"""
mind.py the wired brain. Assembles Phases 1-4 into one object that Alpha's
``Brain`` owns and thinks with.

  GraphMemory  (Phase 1)  -> persistent associative memory   (no 24h wipe)
  CognitiveLoop(Phase 2)  -> perceive -> reason -> act -> reflect, every command
  WorldModel   (Phase 3)  -> world model + GoalTree + ValueSystem + Planner
  LLMRunner    (Phase 4)  -> optional: entity extraction + LLM reasoning fallback

The single principle carries through: every command Alpha handles is one full
cognitive cycle whose *prediction error* strengthens memory, trains the world
model, and moves dopamine value. Nothing here is decorative the loop actually
selects and executes Alpha's real capabilities, and the graph it writes is the
same memory Alpha recalls from next time.

Design constraints honored:
  * Import-safe with no model loaded (llama is lazy; embeddings fall back to the
    dependency-free hashing embedder). So this whole module is unit-testable
    without the GUI or the 1.3GB gguf.
  * Deterministic routing stays authoritative, so wiring the loop in front of the
    existing dispatch never regresses a command users already rely on. The
    Planner / LLM only take over for situations the router can't place.
"""

from __future__ import annotations

import logging
import re
from typing import Callable

from Executive_Drive.CognitiveLoop.action import Effector
from Executive_Drive.CognitiveLoop.loop import CognitiveLoop
from Executive_Drive.CognitiveLoop.types import ActionResult, Decision, Goal, Observation, Percept
from Executive_Drive.CognitiveLoop.working_memory import WorkingMemory
from Memory_Drive.GraphMemory import GraphMemory
from Executive_Drive.WorldModel.goals import GoalNode, GoalTree
from Executive_Drive.WorldModel.integration import ValuedReflector, make_reward_fn
from Executive_Drive.WorldModel.planner import GAMMA as PLANNER_GAMMA
from Executive_Drive.WorldModel.planner import HORIZON as PLANNER_HORIZON
from Executive_Drive.WorldModel.planner import Planner
from Core.config import setting

RECALL_CONTEXT_CONCEPTS = setting("ALPHA_MIND_RECALL_CONTEXT_CONCEPTS", 8,
                                  "Concepts in the recalled-memory block handed to a prompt.")
CONSOLIDATE_DECAY = setting("ALPHA_MIND_CONSOLIDATE_DECAY", 0.98,
                            "Default per-sleep edge decay factor.")
CONSOLIDATE_FLOOR = setting("ALPHA_MIND_CONSOLIDATE_FLOOR", 0.05,
                            "Default edge weight below which a decayed link is pruned.")
from Executive_Drive.WorldModel.value import ValueSystem
from Executive_Drive.WorldModel.world_model import WorldModel

log = logging.getLogger("alpha.mind")

# Handler signature: given the raw command, do the thing and return a short
# outcome label (the world-state the action produced). Returning None means
# "succeeded, nothing notable" and a default "<action>_done" label is used.
Handler = Callable[[str], "str | None"]


def default_goal_tree() -> GoalTree:
    """Alpha's standing purpose, as a small PFC goal hierarchy.

    Abstract root organizes; the concrete leaf carries a ``target_state`` so the
    ValueSystem has something to reward and the Planner something to plan toward.
    States here are the outcome labels handlers emit (e.g. ``assisted``).
    """
    root = GoalNode("Be a genuinely helpful assistant to Nate", level="abstract")
    serve = root.add(GoalNode("Serve the user's request", level="subgoal"))
    serve.add(
        GoalNode(
            "Complete the requested action",
            level="action",
            priority=1.0,
            target_state="assisted",
        )
    )
    return GoalTree(root)


class RoutingReasoner:
    """The loop's reasoning cortex (a structural Reasoner has ``decide``).

    Priority of control, fast to slow, certain to speculative:
      1. Deterministic keyword routing the intent the user almost certainly
         means. Guarantees no regression against Alpha's existing dispatch.
      2. Planner if memory has *learned* transitions for this situation, use
         model-based foresight (this is where inhibitory control / lookahead
         actually bites once Alpha has experience).
      3. LLM reasoner free-form language -> one allowed action, grounded by
         recalled memory. Only if a model is loaded.
      4. Fallback action hand off to Alpha's NLU/Wolfram path.
    """

    def __init__(
        self,
        router: "CommandRouter",
        world_model: WorldModel,
        planner: Planner,
        fallback_action: str,
        llm_reasoner=None,
    ):
        self.router = router
        self.world_model = world_model
        self.planner = planner
        self.fallback_action = fallback_action
        self.llm_reasoner = llm_reasoner

    def decide(
        self, percept: Percept, working_memory: WorkingMemory, actions: list[str]
    ) -> Decision:
        command = percept.observation.text or percept.situation

        # 1. Deterministic intent.
        action = self.router.route(command)
        source = "router"

        # 2. Planner: only if memory already knows how this situation behaves.
        if action is None and self.world_model.known_actions(percept.situation):
            decision = self.planner.decide(percept, working_memory, actions)
            decision.rationale = f"planner: {decision.rationale}"
            return decision

        # 3. LLM reasoning, grounded by recall.
        if action is None and self.llm_reasoner is not None:
            try:
                decision = self.llm_reasoner.decide(percept, working_memory, actions)
                if decision.action in actions:
                    decision.rationale = f"llm: {decision.rationale}"
                    return decision
            except Exception as e:  # a stray model must never break command handling
                log.warning("LLM reasoner failed, using fallback: %s", e)

        # 4. Fallback.
        if action is None:
            action = self.fallback_action
            source = "fallback"

        pred = self.world_model.predict(percept.situation, action)
        return Decision(
            action=action,
            predicted_outcome=pred.next_state,
            confidence=pred.confidence,
            rationale=source,
        )


class CommandRouter:
    """Maps a raw command to a registered action label, deterministically.

    Two tiers: exact-substring keywords (``time`` -> ``get_time``) and regex
    intents (``open X`` -> ``open_app``). This mirrors Alpha's existing
    ``process_command`` dispatch so behavior is preserved exactly; the value add
    is that the choice now flows through the cognitive loop and gets learned.
    """

    def __init__(self) -> None:
        self._keywords: list[tuple[str, str]] = []
        self._patterns: list[tuple[re.Pattern, str]] = []

    def add_keyword(self, keyword: str, action: str) -> None:
        self._keywords.append((keyword.lower(), action))

    def add_pattern(self, pattern: str, action: str) -> None:
        self._patterns.append((re.compile(pattern, re.IGNORECASE), action))

    def route(self, command: str) -> "str | None":
        c = command.lower().strip()
        for keyword, action in self._keywords:
            if keyword in c:
                return action
        for pat, action in self._patterns:
            if pat.search(c):
                return action
        return None


FAILURE_SUFFIXES = ("_error", "_failed", "_unclear", "_timeout")


def is_failure(label) -> bool:
    """An outcome label that reports the capability did not do its job.
    Handlers return labels like 'open_app_error' or 'reminder_time_unclear'
    instead of raising; those are failures, not successes."""
    if label is False or label is None:
        return True
    s = str(label).strip().lower()
    return s in ("failed", "error", "false") or s.endswith(FAILURE_SUFFIXES)


class AlphaMind:
    """The brain, wired. One object Alpha's ``Brain`` holds and thinks through.

    Lifecycle:
        mind = AlphaMind(memory_path=..., llm=optional_LocalLLM)
        mind.register("get_time", handler, keywords=["time"])       # ... all caps
        mind.register("open_app", handler, patterns=[r"open\\s+(.+)"], fallback=True)
        mind.build()
        mind.think(command)     # one full perceive->reason->act->reflect cycle
    """

    FALLBACK_ACTION = "fallback"

    def __init__(
        self,
        memory_path: str = "alpha_graph_memory.sqlite",
        llm=None,
        goal_tree: GoalTree | None = None,
        memory: GraphMemory | None = None,
    ) -> None:
        # --- Phase 1: persistent associative memory (replaces the wiped store) --
        # A host that already holds an embedder (Herzian Code) hands in its own GraphMemory.
        self.memory = memory if memory is not None else GraphMemory(memory_path)

        # --- Phase 4 (optional): language cortex fills the open seams -----------
        self.llm = llm
        self.extractor = None
        self.llm_reasoner = None
        if llm is not None:
            try:
                from Language_Drive.LLMRunner import LLMExtractor, LLMReasoner

                self.extractor = LLMExtractor(llm)
                # remember(text) now auto-populates the graph with real concepts.
                self.extractor.attach_to(self.memory)
                self.llm_reasoner = LLMReasoner(llm)
            except Exception as e:
                log.warning("LLM seams unavailable, running memory-only: %s", e)

        # --- Phase 3: prefrontal layer -----------------------------------------
        self.goal_tree = goal_tree or default_goal_tree()
        self.world_model = WorldModel(self.memory)
        self.value = ValueSystem()
        self.reward_fn = make_reward_fn(self.goal_tree)

        # --- Phase 6: affect ---------------------------------------------------
        # Emotions shift with the same prediction error the loop already emits:
        # valence from reward-prediction error, arousal from surprise. Optional —
        # the loop runs fine without it; an identity gives it a temperament.
        self.affect = None
        try:
            from Emotion_Drive.Affect import AffectiveState
            self.affect = AffectiveState()
        except Exception as e:
            log.warning("Affect unavailable, running without emotion: %s", e)

        # --- action machinery (filled by register(), finalized by build()) -----
        self.effector = Effector()
        self.router = CommandRouter()
        self.actions: list[str] = []
        self._handlers: dict[str, Handler] = {}
        self.loop: CognitiveLoop | None = None
        self.planner: Planner | None = None

    # ---- memory: the part that replaces the 24h wipe ----------------------
    def remember(self, text: str, mentions: list[str] | None = None) -> int:
        """Persist a memory. With the LLM extractor attached, ``text`` alone is
        enough concepts are pulled out and linked. Persistent: it decays, it is
        never wiped on a timer."""
        return self.memory.remember(text, mentions=mentions)

    def recall(self, query: str):
        """Associative recall: cue -> vector seeds -> spreading activation."""
        return self.memory.recall(query)

    def recall_context(self, query: str, max_concepts: int = RECALL_CONTEXT_CONCEPTS) -> str:
        """Compact text block of what this cue brings to mind ready to drop
        into an LLM prompt so answers are grounded in Alpha's own memory."""
        return self.recall(query).as_context(max_concepts=max_concepts)

    def consolidate(self, decay: float = CONSOLIDATE_DECAY, floor: float = CONSOLIDATE_FLOOR) -> int:
        """Sleep-like maintenance: gently decay every synapse toward a floor.
        Weak, unreinforced associations fade; used ones persist. This is what the
        old ``deletion_loop`` should have been forgetting, not amnesia."""
        return self.memory.decay(factor=decay, floor=floor)

    # ---- registering Alpha's real capabilities as the loop's actions ------
    def register(
        self,
        action: str,
        handler: Handler,
        keywords: list[str] | None = None,
        patterns: list[str] | None = None,
    ) -> None:
        """Expose one of Alpha's abilities to the loop.

        ``handler(command) -> outcome_label`` does the real work. ``keywords`` /
        ``patterns`` let the deterministic router pick it. An action with neither
        is reachable only via the Planner or the LLM (or as the fallback)."""
        self._handlers[action] = handler
        self.actions.append(action)

        def tool(observation: Observation, _handler=handler, _action=action) -> ActionResult:
            command = observation.text or observation.situation
            try:
                outcome = _handler(command)
            except Exception as e:
                log.error("handler %s failed: %s", _action, e)
                return ActionResult(outcome=f"{_action}_error", success=False,
                                    detail={"error": str(e)})
            label = str(outcome) if outcome else f"{_action}_done"
            return ActionResult(outcome=label, success=not is_failure(label))

        self.effector.register(action, tool)
        for kw in keywords or []:
            self.router.add_keyword(kw, action)
        for pat in patterns or []:
            self.router.add_pattern(pat, action)

    def build(self) -> "AlphaMind":
        """Finalize the loop once every capability is registered.

        The Planner, RoutingReasoner, ValuedReflector and CognitiveLoop all share
        the one ``self.actions`` list and the one reward function, so foresight,
        action selection and learning stay consistent."""
        if self.FALLBACK_ACTION not in self._handlers:
            # A no-op fallback keeps the loop total even before Alpha wires its
            # NLU path in; Alpha overrides this by registering "fallback" itself.
            self.register(self.FALLBACK_ACTION, lambda cmd: "unhandled")

        self.planner = Planner(
            self.world_model,
            self.value,
            self.goal_tree,
            self.reward_fn,
            actions=self.actions,
            horizon=PLANNER_HORIZON,
            gamma=PLANNER_GAMMA,
        )
        reasoner = RoutingReasoner(
            self.router,
            self.world_model,
            self.planner,
            fallback_action=self.FALLBACK_ACTION,
            llm_reasoner=self.llm_reasoner,
        )
        reflector = ValuedReflector(
            self.memory, self.value, self.goal_tree, self.reward_fn
        )
        self.loop = CognitiveLoop(
            self.memory,
            effector=self.effector,
            reasoner=reasoner,
            reflector=reflector,
            actions=self.actions,
        )
        self.loop.set_goals(
            [Goal(g.description, g.priority) for g in self.goal_tree.leaves()]
        )
        return self

    # ---- the actual thinking ---------------------------------------------
    def _situation_label(self, command: str) -> str:
        """A compact intent label used as the world-model's state.

        Using the routed action's name (or a short slug) as the state rather
        than the full raw sentence is what lets the world model *generalize*:
        every "what time is it" phrasing collapses to the same state, so
        situation->action->outcome statistics actually accumulate."""
        action = self.router.route(command)
        if action:
            return action
        slug = re.sub(r"[^a-z0-9 ]", "", command.lower()).strip()
        return " ".join(slug.split()[:4]) or "unknown"

    def think(self, command: str):
        """Run one full cognitive cycle for a command and return the Cycle.

        This is the payoff: perception recalls related memory, reasoning picks a
        real action (router -> planner -> LLM), the effector executes Alpha's
        actual capability, and reflection turns the prediction error into learning
        graph edges, world-model transitions, and dopamine value all updated."""
        if self.loop is None:
            raise RuntimeError("AlphaMind.build() must be called before think().")
        observation = Observation(
            situation=self._situation_label(command),
            text=command,
            data={"command": command},
        )
        cycle = self.loop.tick(observation)

        # Emotion shifts with this cycle's prediction error: arousal from the
        # outcome surprise, valence from the reward-prediction error the
        # ValuedReflector just computed. Feeling is a readout of how the world is
        # going relative to expectation.
        if self.affect is not None:
            rpe = float(getattr(self.loop.reflector, "last_rpe", 0.0) or 0.0)
            feeling = self.affect.update(surprise=cycle.error.magnitude, rpe=rpe)
        else:
            feeling = None

        log.info(
            "cycle: %r -> %s -> %s (err=%.2f, feeling=%s)",
            command,
            cycle.decision.action,
            cycle.result.outcome,
            cycle.error.magnitude,
            feeling,
        )
        return cycle

    # ---- introspection / foresight ---------------------------------------
    def plan_next(self):
        """Ask the Planner for the best action toward the active goal from the
        current situation Alpha's foresight, exposed."""
        if self.planner is None:
            return None
        goal = self.goal_tree.active_goal()
        state = goal.target_state if goal else "assisted"
        percept = Percept(
            observation=Observation(situation=state, text=""),
            situation=state,
            expected=None,
            surprise=0.0,
        )
        return self.planner.decide(percept, WorkingMemory(), self.actions)

    def feeling(self) -> str | None:
        """Alpha's current emotion label, or None if affect is disabled."""
        return self.affect.emotion() if self.affect is not None else None

    def stats(self) -> dict:
        s = dict(self.memory.stats())
        s["actions"] = len(self.actions)
        s["avg_error"] = round(self.loop.average_error(20), 3) if self.loop else None
        s["llm"] = self.llm is not None
        s["feeling"] = self.feeling()
        return s

    def close(self) -> None:
        self.memory.close()
