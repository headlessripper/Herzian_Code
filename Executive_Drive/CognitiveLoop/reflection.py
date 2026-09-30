"""
Reflection: score the prediction against reality, then learn.

Brain analogy: after acting, higher networks compare what was expected with what
actually happened (metacognition / error detection) and adjust synapses so the
next prediction is better. This is the single learning signal the same
"prediction error" that predictive-coding and dopamine reward-prediction theories
both center on.

Concretely, for outcome learning:
  1. Measure error BEFORE updating: magnitude = 1 - P(actual | situation, action)
     using the current edge weights. Novel/unexpected outcome -> big error.
  2. Strengthen the synapse  situation --action--> actual  (Hebbian).
  3. Store an episodic memory of what happened, for later associative recall.

Because the correct outcome is strengthened each time, P(actual) climbs and error
falls with repetition. If the world changes, the new outcome is rare at first, so
error spikes that spike is exactly the signal that drives re-learning.
"""

from __future__ import annotations

from Core.config import setting

from .types import ActionResult, Decision, Percept, PredictionError

LEARNING_RATE = setting("ALPHA_LOOP_LEARNING_RATE", 1.0,
                        "How strongly a confirmed outcome reinforces situation->action->outcome.")
EXTINCTION_FACTOR = setting("ALPHA_LOOP_EXTINCTION_FACTOR", 0.5,
                            "Multiplier applied to a wrongly-predicted outcome's link.")


class Reflector:
    def __init__(self, memory, learning_rate: float = LEARNING_RATE):
        self.memory = memory
        self.learning_rate = learning_rate

    def reflect(
        self, percept: Percept, decision: Decision, result: ActionResult
    ) -> PredictionError:
        situation = percept.situation
        action = decision.action
        actual = result.outcome

        # 1. Prediction error measured against memory BEFORE we update it.
        magnitude = self._error_before_update(situation, action, actual)
        error = PredictionError(
            magnitude=magnitude,
            predicted=decision.predicted_outcome,
            actual=actual,
            kind="outcome",
        )

        # 2. Learn: strengthen the situation --action--> actual synapse.
        #    Surprising outcomes update more strongly (error-scaled learning).
        weight_delta = self.learning_rate * (0.25 + 0.75 * magnitude)
        self.memory.relate(situation, action, actual, weight_delta=weight_delta)

        # 2b. Extinction: if we predicted a different outcome, weaken that now-wrong
        #     association so a changed world can be relearned quickly.
        predicted = decision.predicted_outcome
        if predicted is not None and predicted != actual:
            self.memory.weaken(situation, action, predicted, factor=EXTINCTION_FACTOR)

        # 3. Episodic trace for associative recall later.
        self.memory.remember(
            f"In '{situation}', doing '{action}' led to '{actual}'.",
            mentions=[situation, action, actual],
        )

        return error

    def _error_before_update(self, situation: str, action: str, actual: str) -> float:
        nbrs = self.memory.neighbors(situation, relation=action)
        total = sum(w for _, w, _ in nbrs)
        if total <= 0:
            return 1.0  # never seen this situation+action: maximal surprise
        w_actual = next((w for n, w, _ in nbrs if n == actual), 0.0)
        p_actual = w_actual / total
        return 1.0 - p_actual
