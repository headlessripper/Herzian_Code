"""
Core affect Alpha's emotions, driven by the same prediction error that drives
its learning.

Grounding (affective neuroscience + Russell's circumplex model of core affect):

  * Emotion is not a discrete list bolted on; it's a point in a 2-D space of
    **valence** (unpleasant ↔ pleasant) and **arousal** (calm ↔ activated). Named
    feelings are regions of that space.
  * **Valence tracks reward-prediction error.** Dopamine RPE outcomes better or
    worse than expected is the neural signal of "this is going well / badly."
    Positive RPE lifts valence; negative RPE drops it. The loop already computes
    this (ValueSystem / ValuedReflector.last_rpe).
  * **Arousal tracks surprise.** The magnitude of the outcome prediction error —
    how unexpected the world just was raises arousal (orienting response). The
    loop already computes this (PredictionError.magnitude).
  * **Emotion is fast, mood is slow.** Feelings spike on an event then relax back
    toward a baseline (affective homeostasis); mood is the slow-moving baseline
    that sustained experience drifts. Both are here.
  * **Personality sets reactivity and baseline.** Extraversion → bigger positive
    swings and a sunnier baseline; Neuroticism → bigger negative swings, higher
    resting arousal, a lower baseline. These come straight from the Identity
    temperament (reward/threat sensitivity), so an Alpha *feels* like itself.

So: every cognitive cycle emits (surprise, rpe); this turns that into a shifting
feeling that then colors how Alpha reasons and speaks a real affect loop.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass

from Core.config import setting

_BASE_AROUSAL = setting("ALPHA_AFFECT_BASE_AROUSAL", 0.1, "Resting arousal (0 calm .. 1 activated).")
_REWARD_SENS = setting("ALPHA_AFFECT_REWARD_SENSITIVITY", 0.7,
                       "Default valence swing per unit of good news (temperament overrides).")
_THREAT_SENS = setting("ALPHA_AFFECT_THREAT_SENSITIVITY", 0.7,
                       "Default valence swing per unit of bad news (temperament overrides).")
_DECAY = setting("ALPHA_AFFECT_DECAY", 0.25, "Pull of feelings back toward baseline per update.")
_MOOD_RATE = setting("ALPHA_AFFECT_MOOD_RATE", 0.02, "How fast mood drifts toward recent feelings.")
_VALENCE_GAIN = setting("ALPHA_AFFECT_VALENCE_GAIN", 0.6, "Scale of valence changes.")
_AROUSAL_GAIN = setting("ALPHA_AFFECT_AROUSAL_GAIN", 0.8, "Scale of arousal changes.")
_AROUSAL_SURPRISE_SHARE = setting("ALPHA_AFFECT_AROUSAL_SURPRISE_SHARE", 0.6,
                                  "Share of an arousal jump driven by surprise (the rest by reward size).")
_VALENCE_BAND = setting("ALPHA_AFFECT_VALENCE_BAND", 0.15,
                        "Valence beyond +/- this reads as pleasant/unpleasant rather than neutral.")
_AROUSAL_BANDS = setting("ALPHA_AFFECT_AROUSAL_BANDS", [0.33, 0.66],
                         "Arousal below the first is low, above the second is high.")


def _clamp(x: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, x))


# Named regions of the valence × arousal plane (the circumplex).
_GRID = {
    "pos": {"high": "excited", "mid": "pleased", "low": "content"},
    "neu": {"high": "alert", "mid": "neutral", "low": "calm"},
    "neg": {"high": "distressed", "mid": "disappointed", "low": "gloomy"},
}


@dataclass
class AffectiveState:
    """Alpha's momentary feeling and slow-moving mood."""

    valence: float = 0.0          # -1 unpleasant .. +1 pleasant
    arousal: float = _BASE_AROUSAL  # 0 calm .. 1 activated
    mood: float = 0.0             # slow valence baseline feelings relax toward
    arousal_baseline: float = _BASE_AROUSAL

    # Reactivity (set from personality/temperament).
    reward_sensitivity: float = _REWARD_SENS
    threat_sensitivity: float = _THREAT_SENS

    # Dynamics.
    decay: float = _DECAY         # pull back toward baseline each update
    mood_rate: float = _MOOD_RATE  # how fast mood drifts toward recent valence
    valence_gain: float = _VALENCE_GAIN
    arousal_gain: float = _AROUSAL_GAIN

    # ---- the update: prediction error -> feeling -------------------------
    def shift(self, dv: float, da: float) -> None:
        """Move the feeling directly, e.g. bracing when something that hurt before
        comes back (the amygdala acts before the event, not after)."""
        self.valence = _clamp(self.valence + dv, -1.0, 1.0)
        self.arousal = _clamp(self.arousal + da, 0.0, 1.0)

    def update(self, surprise: float, rpe: float, alert: float = 0.0) -> str:
        """Shift the feeling given one cycle's outcome prediction error
        (`surprise`, 0..1) and reward-prediction error (`rpe`, signed). Returns
        the resulting emotion label."""
        surprise = _clamp(surprise, 0.0, 1.0)
        rpe = _clamp(rpe, -1.0, 1.0)

        # 1. Homeostasis: feelings relax toward baseline before the new event.
        self.valence += self.decay * (self.mood - self.valence)
        self.arousal += self.decay * (self.arousal_baseline - self.arousal)

        # 2. Event impact. Valence swing is asymmetric gains scaled by reward
        #    sensitivity, losses by threat sensitivity (loss aversion, tuned by
        #    personality).
        if rpe >= 0:
            dv = self.reward_sensitivity * rpe
        else:
            dv = self.threat_sensitivity * rpe
        self.valence = _clamp(self.valence + self.valence_gain * dv, -1.0, 1.0)

        # Arousal rises with surprise and with the sheer size of the RPE.
        da = self.arousal_gain * (_AROUSAL_SURPRISE_SHARE * surprise
                                  + (1.0 - _AROUSAL_SURPRISE_SHARE) * abs(rpe))
        self.arousal = _clamp(self.arousal + da + max(0.0, alert), 0.0, 1.0)

        # 3. Mood drifts slowly toward how things have actually been going.
        self.mood = _clamp(self.mood + self.mood_rate * (self.valence - self.mood), -1.0, 1.0)

        return self.emotion()

    # ---- naming the feeling ----------------------------------------------
    def emotion(self) -> str:
        lo, hi = _AROUSAL_BANDS
        vband = ("pos" if self.valence > _VALENCE_BAND
                 else ("neg" if self.valence < -_VALENCE_BAND else "neu"))
        aband = "high" if self.arousal > hi else ("low" if self.arousal < lo else "mid")
        return _GRID[vband][aband]

    def describe(self) -> str:
        return (f"{self.emotion()} (valence {self.valence:+.2f}, arousal {self.arousal:.2f}, "
                f"mood {self.mood:+.2f})")

    def as_dict(self) -> dict:
        return asdict(self)

    # ---- personality sets the emotional set-point ------------------------
    def configure(self, reward_sensitivity: float, threat_sensitivity: float,
                  mood_baseline: float, arousal_baseline: float) -> "AffectiveState":
        """Give this feeling-system a temperament: how hard it swings and where it
        rests. Called with values derived from the Identity."""
        self.reward_sensitivity = reward_sensitivity
        self.threat_sensitivity = threat_sensitivity
        self.mood = _clamp(mood_baseline, -1.0, 1.0)
        self.valence = self.mood
        self.arousal_baseline = _clamp(arousal_baseline, 0.0, 1.0)
        self.arousal = self.arousal_baseline
        return self


def mood_baseline_from_traits(traits) -> float:
    """Resting valence: extraverts sit a touch above neutral, neurotics below."""
    u = traits.unit()
    return _clamp(0.15 * (u["extraversion"] - 0.5) * 2
                  - 0.25 * (u["neuroticism"] - 0.5) * 2
                  + 0.05 * (u["agreeableness"] - 0.5) * 2, -0.4, 0.3)


def arousal_baseline_from_traits(traits) -> float:
    """Resting arousal: anxious (neurotic) and lively (extravert) minds idle higher."""
    u = traits.unit()
    return _clamp(0.10 + 0.15 * u["neuroticism"] + 0.05 * u["extraversion"], 0.05, 0.4)
