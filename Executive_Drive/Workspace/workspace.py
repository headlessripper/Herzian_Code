"""GlobalWorkspace the centerpiece: one integrated cognitive moment per turn.

It gathers what surfaces (recent dialogue + recalled memory), fuses it with identity
and mood into a single natural reply, then reflects encoding what mattered and
letting the exchange shift affect. Conversation is what the mind does; recall and
encoding are reflexes around it, not chosen actions.
"""

from __future__ import annotations

import logging
import math
import re
import time

import numpy as np

from Memory_Drive.Working.working_memory import WorkingMemory
from Memory_Drive.Episodic.episodic import EpisodicMemory
from Memory_Drive.Working.salience import SalienceGate
from Motivation_Drive.Reward.reward import text_valence as _valence
from Motivation_Drive.Reward.reward import RewardSignal
from Core import telemetry
from Core.config import setting
from Core.system_msg import msg, render
from Emotion_Drive.Arousal.volatility import AROUSAL as VOL_AROUSAL, BELIEF_MIN as VOL_BELIEF_MIN
from Emotion_Drive.Arousal.volatility import LEARN_GAIN as VOL_LEARN_GAIN
from Emotion_Drive.Affect.aversion import AROUSAL as FEAR_AROUSAL, VALENCE as FEAR_VALENCE
from Core import clock

# ---- settings (.env) ----------------------------------------------------------
REPLY_MAX_TOKENS = setting("ALPHA_WS_REPLY_MAX_TOKENS", 200, "Token budget for Alpha's reply.")
REPLY_TEMPERATURE = setting("ALPHA_WS_REPLY_TEMPERATURE", 0.7, "Sampling temperature for Alpha's reply.")
PROMPT_TOKEN_BUDGET = setting("ALPHA_WS_PROMPT_TOKEN_BUDGET", 4000,
                              "Tokens the reply prompt (persona + recall + history) is trimmed to.")
REASON_MAX_TOKENS = setting("ALPHA_WS_REASON_MAX_TOKENS", 120, "Token budget for the think-it-through pass.")
REASON_TEMPERATURE = setting("ALPHA_WS_REASON_TEMPERATURE", 0.5, "Temperature for the think-it-through pass.")
REASON_MAX_STEPS = setting("ALPHA_WS_REASON_MAX_STEPS", 5, "Reasoning steps kept from that pass.")
REASON_MIN_WORDS = setting("ALPHA_WS_REASON_MIN_WORDS", 4,
                           "Turns shorter than this never trigger reasoning (greetings, small talk).")
REASON_LONG_QUESTION_WORDS = setting("ALPHA_WS_REASON_LONG_QUESTION_WORDS", 12,
                                     "A question at least this long is worth reasoning through.")
REASON_PROMPT_CHARS = setting("ALPHA_WS_REASON_PROMPT_CHARS", 3000,
                              "Characters of recall + history the think-it-through pass may read (keeps it cheap).")
GIST_MIN_CHARS = setting("ALPHA_WS_GIST_MIN_CHARS", 0,
                         "Exchanges shorter than this keep their own words as the gist, with no model call (0: always gist).")
GIST_MAX_TOKENS = setting("ALPHA_WS_GIST_MAX_TOKENS", 40, "Token budget for an episode's one-line gist.")
GIST_TEMPERATURE = setting("ALPHA_WS_GIST_TEMPERATURE", 0.3, "Temperature for an episode's gist.")
FOLLOWUP_MAX_TOKENS = setting("ALPHA_WS_FOLLOWUP_MAX_TOKENS", 60, "Token budget for a same-turn curious follow-up.")
FOLLOWUP_TEMPERATURE = setting("ALPHA_WS_FOLLOWUP_TEMPERATURE", 0.8, "Temperature for a curious follow-up.")
FOLLOWUP_SIMILARITY = setting("ALPHA_WS_FOLLOWUP_SIMILARITY", 0.6,
                              "A follow-up this word-similar to the reply is dropped as an echo.")
INITIATE_MAX_TOKENS = setting("ALPHA_WS_INITIATE_MAX_TOKENS", 120, "Token budget for a self-initiated line.")
INITIATE_TEMPERATURE = setting("ALPHA_WS_INITIATE_TEMPERATURE", 0.85, "Temperature for a self-initiated line.")
KEYWORDS_PER_TURN = setting("ALPHA_WS_KEYWORDS_PER_TURN", 6, "Keyword cues extracted from a turn.")
RECALL_K = setting("ALPHA_WS_RECALL_K", 5, "Most memories surfaced per turn.")
RECALL_MIN_SIM = setting("ALPHA_WS_RECALL_MIN_SIM", 0.3,
                         "Least a memory must match the turn to come to mind (none may).")
RECALL_MAX_READ = setting("ALPHA_WS_RECALL_MAX_READ", 2,
                          "Most facts from reading among a turn's memories (lived memories come first).")
RECALL_MAX_DREAM = setting("ALPHA_WS_RECALL_MAX_DREAM", 1,
                           "Most dreams among a turn's memories; none when the turn asks a question.")
RECALL_HOPS = setting("ALPHA_WS_RECALL_HOPS", 1,
                      "Memories reached by a second hop: a name in a recalled lived memory, used as a new cue.")
RECALL_BRIDGED = setting("ALPHA_WS_RECALL_BRIDGED", 1,
                         "Associative leaps per turn: a memory reached only by spreading activation (a concept "
                         "that passed the recall/bridge gate but not the cue itself), kept even when its words "
                         "do not match the turn.")
SESSION_RECALL_K = setting("ALPHA_SESSION_RECALL_K", 3,
                           "Memories of the previous conversation brought in when a turn asks about the past.")
PERSON = "user"            # who is talking when no People organ is wired (one person)
_PRIVATE_SOURCES = ("lived", "general")
# Follow-ups are for things with an outcome worth asking about, not routine plans.
_OUTCOME = re.compile(r"\b(exam|test|interview|appointment|result|results|trip|travel|flight|match|game|race|"
                      r"surgery|operation|hospital|doctor|scan|audition|presentation|deadline|application|offer|"
                      r"wedding|birth|baby|move|moving|competition|tournament|recital|graduation|court|visa)\w*",
                      re.IGNORECASE)
_ROUTINE = re.compile(r"\b(later|tonight|tomorrow|weekend|house|church|market|gym|mall|shop|shopping|visit|"
                      r"see|seeing|lunch|dinner|walk|living|cousins?|friends?)\b", re.IGNORECASE)
_CENSOR_GENERIC = frozenset("""user users shared said says told mentioned works work working lives live living
person people they their them have with from that this about near small today really being going doing makes
made like likes still also just name names called getting married every night day week month year years months
weeks days good great time thing things about would could should there where which while""".split())   # what a person told, or what was worked out from it
_PAST_CUES = ("last time", "before", "yesterday", "earlier", "remember when", "what did we talk",
              "previous", "last week", "the other day", "we talked", "we spoke", "did i tell you")
RECALL_CONTEXT_WEIGHT = setting("ALPHA_WS_RECALL_CONTEXT_WEIGHT", 0.1,
                                "How much recency and mood can reorder memories that match the turn.")
SEMANTIC_RECALL_K = setting("ALPHA_WS_SEMANTIC_RECALL_K", 4, "Observations from flat semantic recall.")
EPISODIC_RECALL_K = setting("ALPHA_WS_EPISODIC_RECALL_K", 3, "Episodes from episodic recall.")
from Memory_Drive.GraphMemory.graph_memory import SEED_SIMILAR_FLOOR, SEED_SIMILAR_K  # noqa: E402
LEARN_MIN = setting("ALPHA_WS_LEARN_MIN", 0.1,
                    "Learned reason-vs-answer preference needed before it overrides the heuristic.")
USEFUL_RELEVANCE = setting("ALPHA_WS_USEFUL_RELEVANCE", 0.4,
                           "Relevance of recalled memory for a turn to count it as useful.")
ENCODE_SENTIMENT = setting("ALPHA_WS_ENCODE_SENTIMENT", 0.5,
                           "Sentiment strength that alone makes a turn worth encoding.")
NOVELTY_NO_RECALL = setting("ALPHA_WS_NOVELTY_NO_RECALL", 1.0,
                            "Heuristic novelty when nothing was recalled (no predictive organ).")
NOVELTY_RECALLED = setting("ALPHA_WS_NOVELTY_RECALLED", 0.3,
                           "Heuristic novelty when something was recalled (no predictive organ).")
THR_ENCODE = setting("ALPHA_WS_THRESHOLD_ENCODE", [0.5, 0.2, 0.9],
                     "Adaptive encode threshold: initial, min, max.")
THR_RECALL = setting("ALPHA_WS_THRESHOLD_RECALL", [0.5, 0.2, 0.9],
                     "Adaptive recall threshold: initial, min, max.")
# Bridged activation is damped by hop decay x bridge decay on every is_a hop, so it
# lands around 0.01-0.1, an order of magnitude below direct recall.
THR_BRIDGE = setting("ALPHA_WS_THRESHOLD_BRIDGE", [0.02, 0.002, 0.2],
                     "Adaptive cross-episode (bridge) threshold: initial, min, max.")
REACTION_MIN = setting("ALPHA_WS_REACTION_MIN", -0.2,
                       "Tone of the user's next message below which a reply's recall counts as not useful.")
REACTION_GAP_S = setting("ALPHA_WS_REACTION_GAP_S", 1800.0,
                         "A message this long after a reply is a new start, not a reaction to it.")
PC_GAP_SCALE_S = setting("ALPHA_WS_PC_GAP_SCALE_S", 86400.0,
                         "Reply gap (seconds) that reads as 1.0 in the predictive organ's context.")
ANTICIPATE_K = setting("ALPHA_ANTICIPATE_K", 2, "Memories fetched by the predictor's anticipation per turn.")
ANTICIPATE_MIN_SIM = setting("ALPHA_ANTICIPATE_MIN_SIM", 0.35,
                             "Least similarity a memory needs to be fetched by anticipation.")
ANTICIPATE_MIN_HELDOUT = setting("ALPHA_ANTICIPATE_MIN_HELDOUT", 20,
                                 "Held-out transitions the predictor needs before its skill is trusted to steer recall.")
ANTICIPATE_MIN_SKILL = setting("ALPHA_ANTICIPATE_MIN_SKILL", 0.0,
                               "Held-out skill (vs same-as-last) the predictor needs before it steers recall.")

log = logging.getLogger("alpha.cognition")

# Sentinel returned by _respond when the LLM call fails or comes back empty.
# Never worth remembering process()/_reflect() check for it and skip
# adding it to working memory / encoding it as an episode.
_FAILED_REPLY = "…"

_STOPWORDS = {
    "this", "that", "with", "have", "from", "your", "about", "what", "when",
    "where", "which", "would", "could", "there", "their", "them", "then",
    "just", "like", "want", "need", "know", "tell", "make", "very", "really",
}
# Feelings intense enough to be worth a "think before you speak" moment. These are
# exactly the activating (high-arousal) regions the affect grid emits the "high"
# band of each valence: excited (pos), alert (neu), distressed (neg). Anything else
# it names (pleased, content, neutral, calm, disappointed, gloomy) is calm enough to
# answer without a consequence check. (Salience keeps its own copy, on a separate
# phase's change; not shared here to avoid colliding with that in-flight edit.)
_HIGH_AROUSAL = {"excited", "alert", "distressed"}

# Learned reasoning-arm signal below this leaves the heuristic in charge.
_LEARN_MIN = LEARN_MIN

# Turns that look like they need working-through. "how" is spelled out in specific
# forms so it doesn't match "show". Bare "if " is caught only inside a long question.
_REASONING_CUES = (
    "why", "how do", "how does", "how did", "how can", "how many", "how come",
    "explain", "compare", "difference between", "calculate", "solve", "work out",
    "figure out", "decide", "should i", "what if", "because", "reason",
    "step by step", "prove",
)


def _keywords(text: str, k: int = KEYWORDS_PER_TURN) -> list[str]:
    seen: list[str] = []
    for w in re.findall(r"[a-zA-Z]{4,}", (text or "").lower()):
        if w not in _STOPWORDS and w not in seen:
            seen.append(w)
    return seen[:k]


_CONVERSATION_RULES = msg("workspace/conversation_rules")


def _words(text: str) -> list[str]:
    import re
    return re.findall(r"[a-z0-9']+", (text or "").lower())


def _too_similar(a: str, b: str, thresh: float = FOLLOWUP_SIMILARITY) -> bool:
    """Jaccard overlap of word sets >= thresh (a near-duplicate line)."""
    try:
        A, B = set(_words(a)), set(_words(b))
        if not A or not B:
            return False
        return len(A & B) / len(A | B) >= thresh
    except Exception:
        return False


def _flatten_messages(messages: list[dict]) -> tuple[str | None, str]:
    """Flatten chat-role messages into (system_text, prompt_text) for legacy
    ask/ask_stream LLMs that only understand a single prompt + system string.
    No dialogue labels or "Alpha:"/"User:" cues are added here that completion-
    style scaffolding is exactly what A1 removes, and reintroducing it in the
    fallback would just relocate the bug. Real LocalLLM always exposes chat/
    chat_stream, so production never takes this path; it exists only so older
    ask-only fakes in tests keep working."""
    sys_parts = [m.get("content", "") for m in messages if m.get("role") == "system"]
    other_parts = [m.get("content", "") for m in messages if m.get("role") != "system"]
    system = "\n\n".join(p for p in sys_parts if p) or None
    prompt = "\n\n".join(p for p in other_parts if p)
    return system, prompt


def _echoes_persona(text: str, identity) -> bool:
    """True if `text` shares a run of >= 6 consecutive words with the identity's
    self_narrative (i.e. it is reciting the persona)."""
    try:
        nar = getattr(identity, "self_narrative", "") if identity is not None else ""
        nw, tw = _words(nar), _words(text)
        if len(nw) < 6:
            return False
        joined = " ".join(tw)
        return any(" ".join(nw[i:i + 6]) in joined for i in range(len(nw) - 5))
    except Exception:
        return False


class GlobalWorkspace:
    def __init__(self, llm, memory, affect=None, identity=None, narrate=None,
                 working=None, episodic=None, salience=None,
                 self_model=None, user_model=None, drives=None, simulator=None,
                 controller=None, reasoning_policy=None, predictor=None,
                 appraiser=None, thresholds=None, inquiry=None, volatility=None,
                 progress=None, aversion=None, anticipate=True, retriever=None,
                 expectations=None, people=None, person_organs=None, followups_for=None,
                 recall_gate=False, censor=False):
        self.llm = llm
        self.followups_for = followups_for  # Phase 15-E: person id -> their follow-ups
        self.recall_gate = recall_gate      # Phase 15-E: decide whether to search memory
        self.censor = censor                # Phase 15-E: a veto before speaking
        self._session_turns = 0
        self.people = people                # Phase 15-C: who Alpha knows and who is talking
        self.person_organs = person_organs  # person id -> (user model, fear marks)
        self._recognition = None
        if expectations is None:
            from Emotion_Drive.Arousal.expectation import Expectations
            expectations = Expectations()
        self.expectations = expectations  # Phase 14: what is usual (surprise) and expected (outcome)
        self._pending = None              # Phase 14: last reply, judged by the user's next message
        self._session = None              # Phase 15-A: this conversation's id
        self._last_turn_at = None
        self._from_last_talk = set()      # memories brought in from the previous conversation
        self.anticipate = anticipate    # Phase 13: the predictor's guess is a memory query
        self.retriever = retriever      # Phase 13: a learned head for which memory will help
        self.inquiry = inquiry          # Phase 8b: wonders kept as questions to look up
        self.volatility = volatility    # Phase 11: the surprise reset (noradrenaline)
        self.progress = progress        # Phase 11: curiosity from learning progress
        self.aversion = aversion        # Phase 11: one hurtful moment marks its topic
        self.memory = memory
        self.affect = affect
        self.identity = identity
        self.narrate = narrate or (lambda kind, text: None)
        self.working = working or WorkingMemory()
        self.episodic = episodic or EpisodicMemory(memory)
        self.salience = salience or SalienceGate()
        self.self_model = self_model
        self.user_model = user_model
        self.drives = drives
        self.simulator = simulator
        self.controller = controller
        self.reasoning_policy = reasoning_policy
        self.predictor = predictor
        self.appraiser = appraiser
        self.thresholds = thresholds
        if self.appraiser is not None:
            try:
                self.memory.set_extractor(self.appraiser.concepts_of)
            except Exception as e:
                log.error("set_extractor failed: %s", e)
        # Adaptive encode/recall thresholds, if a ThresholdStore was supplied; else
        # None so every appraisal-guarded gate below falls back to its own default.
        self._encode_thr = (self.thresholds.get("encode", *THR_ENCODE)
                            if self.thresholds is not None else None)
        self._recall_thr = (self.thresholds.get("recall", *THR_RECALL)
                            if self.thresholds is not None else None)
        self._build_bridge_thr()
        self._reward = RewardSignal()
        self._reasoning_choice = None   # (bucket, arm) chosen this turn, or None
        self._last_cue = None           # previous turn's embedding, for the predictor
        self._last_ctx = None           # (mind state, clock) when _last_cue was made
        self._appraisal = None          # this turn's Appraisal, or None (computed in process())
        self._prev_surprise = 1.0       # last turn's learned_surprise, for predictive-usefulness
        self._last_recall_acts = []     # activations of concepts recalled last turn
        self._last_recall_cands = []    # activations of every direct candidate, gated or not
        self._last_bridge_acts = []     # activations of surviving *bridged* concepts, last turn
        self._last_bridge_cands = []    # activations of every bridged candidate, gated or not
        self._last_recalled = []        # what recall surfaced this turn (Proving Ground reads it)

    def _build_bridge_thr(self):
        """Adaptive gate for cross-episode (bridged) concept recall -- a higher-noise
        bar than direct recall, since bridged concepts arrived via is_a inference
        rather than a direct seed match. None (no gate) when no ThresholdStore was
        supplied, matching _encode_thr/_recall_thr's fallback."""
        self._bridge_thr = (self.thresholds.get("bridge", *THR_BRIDGE)
                            if getattr(self, "thresholds", None) else None)

    # ---- the turn ---------------------------------------------------------
    def process(self, user_text: str) -> str:
        user_text = (user_text or "").strip()
        if not user_text:
            return ""
        if self.inquiry is not None:
            try:
                self.inquiry.user_spoke()        # any open question to the user is answered now
            except Exception as e:
                log.error("inquiry user_spoke failed: %s", e)

        self._reasoning_choice = None
        self._track_session()
        if getattr(self, "volatility", None) is not None:
            try:
                self.volatility.relax()          # the alarm fades between talks, not only per turn
            except Exception as e:
                log.error("volatility relax failed: %s", e)
        self.working.add("user", user_text)
        self._say_thought(f'perceiving "{user_text}"')

        self._appraisal = None
        if self.appraiser is not None:
            try:
                known = ""
                people = getattr(self, "people", None)
                if self.user_model is not None and (people is None or people.fairly_sure()):
                    known = "\n".join(f"- {b}" for b in self.user_model.beliefs())
                self._appraisal = (self.appraiser.appraise(
                    user_text, recalled=[], history=self.working.as_context(),
                    surprise=None, known=known)          # surprise is filled in _reflect; novelty here is 0
                    if known else self.appraiser.appraise(
                    user_text, recalled=[], history=self.working.as_context(), surprise=None))
            except Exception as e:
                log.error("appraisal failed: %s", e)
                self._appraisal = None
        self._recognize(user_text)
        self._brace()
        self._check_beliefs()

        cues = _keywords(user_text)
        mode = "normal"
        if getattr(self, "recall_gate", False):
            from .recall_gate import decide
            mode = decide(user_text, getattr(self, "_appraisal", None))
        self._recall_mode = mode
        if mode == "skip":                          # small talk: no memory search
            self._say_thought("small talk: not searching memory")
            self._last_recall_acts, self._last_recall_cands = [], []
            self._last_bridge_acts, self._last_bridge_cands = [], []
            self._recall_relevance = None
            recalled = []
        elif self.appraiser is not None:
            # THE SEAM: concept-spread recall is the single path once an appraiser
            # is wired. With appraiser=None this branch never runs, so the
            # controller/_recall_semantic path below stays byte-identical.
            from .recall_gate import DEEP_EXTRA
            recalled = self._recall_concepts(user_text, k=RECALL_K + (DEEP_EXTRA if mode == "deep" else 0))
        elif self.controller is not None:
            try:
                recalled = self.controller.retrieve_texts(user_text, k=RECALL_K)
            except Exception as e:
                log.error("controller retrieve failed, using fallback: %s", e)
                recalled = self._recall_semantic(user_text) + [e2.text for e2 in self._recall_episodes(user_text)]
        else:
            recalled = self._recall_semantic(user_text) + [e2.text for e2 in self._recall_episodes(user_text)]
        # Dedupe while preserving order
        deduped = []
        for r in recalled:
            if r not in deduped:
                deduped.append(r)
        recalled = deduped
        if recalled:
            self._say_thought("recalling: " + "; ".join(recalled[:2]))
        if mode != "skip":
            recalled += self._predictive_recall(user_text, recalled)
        recalled += self._last_conversation(user_text, recalled)
        recalled = self._discreet(recalled)
        self._last_recalled = list(recalled)

        confidence = self._confidence(recalled, self._feeling())
        if confidence is not None:
            self._say_thought(f"confidence: {confidence.level} {confidence.reason}")

        reply = self._respond(user_text, recalled, confidence)
        if reply != _FAILED_REPLY:
            self.working.add("alpha", reply)

        self._reflect(user_text, reply, recalled, cues)
        reply = self._maybe_wonder(reply)
        return reply

    def _confidence(self, recalled, feeling):
        """How sure Alpha is: from how well what came to mind fits the turn
        when recall measured that, else from how much came to mind."""
        if self.self_model is None:
            return None
        rel = getattr(self, "_recall_relevance", None) if self.appraiser is not None else None
        if getattr(self, "_recall_mode", "normal") == "skip":
            return None                           # nothing was searched: nothing to be (un)sure of
        if rel is None:
            return self.self_model.assess(recalled, feeling)
        return self.self_model.assess(recalled, feeling, relevance=rel)

    # ---- recall -----------------------------------------------------------
    def _recall_semantic(self, text: str) -> list[str]:
        try:
            return list(self.memory.recall(text, reinforce=False).observations[:SEMANTIC_RECALL_K])
        except Exception as e:
            log.error("semantic recall failed: %s", e)
            return []

    def _recall_episodes(self, text: str):
        try:
            return self.episodic.recall(text, k=EPISODIC_RECALL_K)
        except Exception as e:
            log.error("episodic recall failed: %s", e)
            return []

    def _predictive_recall(self, user_text: str, recalled: list[str]) -> list[str]:
        """Phase 13: memories fetched by prediction rather than by the words
        said. The predictor's guess at where the conversation is heading, and
        the learned retriever's guess at which memory will help, are each a
        query by vector into memory. Each is used only once it has earned it.
        Returns the new memories (never ones already recalled). Fail-soft."""
        self._turn_vec = None
        anticipate = getattr(self, "anticipate", False) and self.predictor is not None
        if not anticipate and getattr(self, "retriever", None) is None:
            return []
        if not hasattr(self.memory, "recall_by_vector"):
            return []
        turn = self._embed_turn(user_text)
        self._turn_vec = turn
        if turn is None:
            return []
        added: list[str] = []

        def take(hits, label):
            got = [t for _, t, _ in hits if t not in recalled and t not in added]
            if got:
                added.extend(got)
                self._say_thought(f"{label}: " + "; ".join(got[:2]))

        if anticipate:
            try:
                skill = self.predictor.heldout_skill() if hasattr(self.predictor, "heldout_skill") else None
                if (skill is not None and skill.get("n", 0) >= ANTICIPATE_MIN_HELDOUT
                        and skill.get("skill_copy", -1.0) >= ANTICIPATE_MIN_SKILL):
                    cue = turn
                    if getattr(self.predictor, "cue_dim", None) == 2 * turn.size:
                        cue = np.concatenate([turn, np.zeros_like(turn)]).astype(np.float32)
                    pred = self.predictor.predict(cue, context=self._predictor_context())
                    take(self.memory.recall_by_vector(pred, ANTICIPATE_K, ANTICIPATE_MIN_SIM), "anticipating")
            except Exception as e:
                log.error("anticipatory recall failed: %s", e)
        head = getattr(self, "retriever", None)
        if head is not None and head.ready:
            try:
                from Memory_Drive.Plasticity.retriever import K as R_K, MIN_SIM as R_MIN_SIM
                pred = head.predict(turn)
                if pred is not None:
                    take(self.memory.recall_by_vector(pred, R_K, R_MIN_SIM), "this may help")
            except Exception as e:
                log.error("learned recall failed: %s", e)
        return added

    def _track_session(self, now: float | None = None) -> str:
        """Which conversation this turn belongs to: a new one after
        SESSION_GAP_S of silence. A restart within the gap continues the
        conversation the newest lived memory belongs to."""
        from Memory_Drive.GraphMemory.graph_memory import SESSION_GAP_S
        now = clock.now() if now is None else now
        last = getattr(self, "_last_turn_at", None)
        before = getattr(self, "_session", None)
        if before is None:
            try:
                prev = self.memory.storage.last_session(self._person())
            except Exception:
                prev = None
            if prev and now - prev[1] <= SESSION_GAP_S:
                self._session = prev[0]
        elif last is not None and now - last > SESSION_GAP_S:
            self._session = None
        if getattr(self, "_session", None) is None:
            self._session = f"s{int(now)}"
            self._session_turns = 0
            if getattr(self, "people", None) is not None:
                self.people.begin()                # a new conversation: who is it this time?
                self._switch_person(self.people.current, keep_session=True)
        self._last_turn_at = now
        self._session_turns = getattr(self, "_session_turns", 0) + 1
        return self._session

    def _person(self) -> str:
        people = getattr(self, "people", None)
        return (people.current or PERSON) if people is not None else PERSON

    def _recognize(self, user_text: str) -> None:
        """Phase 15-C: who is talking, from what they say and how they write.
        A change of speaker swaps in their model and fear marks and starts a
        new conversation."""
        people = getattr(self, "people", None)
        self._recognition = None
        if people is None:
            return
        a = getattr(self, "_appraisal", None)
        before = people.current
        try:
            # a question cannot contradict what Alpha believes about the speaker
            contra = 0.0 if getattr(a, "intent", "") == "question" else float(getattr(a, "contradicts", 0.0) or 0.0)
            if contra and self._own_change(user_text):
                contra = 0.0         # "I moved", "I went back to my old town": their life, not a stranger
            r = people.observe(user_text, name=getattr(a, "speaker_name", None),
                               other=bool(getattr(a, "speaker_new", False)),
                               contradicts=contra,
                               relation=getattr(a, "speaker_relation", None))
            people.save()
        except Exception as e:
            log.error("recognition failed: %s", e)
            return
        self._recognition = r
        if r.person != before:
            self._switch_person(r.person, keep_session=before is None)
            name = people.name_of(r.person)
            self._say_thought("someone new, I think" if r.new_person and not people.people[r.person].name
                              else f"I think this is {name} now")

    def _own_change(self, user_text: str) -> bool:
        """The message says their life changed, or names what they themselves
        held before: knowing someone's old town is evidence it is them."""
        from Self_Drive.SelfModel.user_model import says_changed
        if says_changed(user_text):
            return True
        um = getattr(self, "user_model", None)
        if um is None or not hasattr(um, "past"):
            return False
        said = (user_text or "").lower()
        for p in um.past():
            for m in re.finditer(r"[A-Za-z][A-Za-z'-]{3,}|\d+", p.get("text", "")):
                w = m.group(0)
                if (w.isdigit() or (w[0].isupper() and m.start() > 0)) and w.lower() in said \
                        and w.lower() not in _STOPWORDS:
                    return True
        return False

    def _switch_person(self, pid: str, keep_session: bool = False) -> None:
        organs = getattr(self, "person_organs", None)
        if organs is not None:
            try:
                self.user_model, self.aversion = organs(pid)
            except Exception as e:
                log.error("loading %s's model failed: %s", pid, e)
        if not keep_session:                       # a new conversation, with someone else
            now = clock.now()
            self._session, self._last_turn_at = f"s{int(now * 1000)}", now
            self._session_turns = 1

    # ---- follow-ups (Phase 15-E) ------------------------------------------
    def _my_follow_ups(self):
        fn = getattr(self, "followups_for", None)
        if fn is None:
            return None
        people = getattr(self, "people", None)
        if people is not None and not people.fairly_sure():
            return None                        # not sure who this is: nobody's intentions come up
        try:
            return fn(self._person())
        except Exception as e:
            log.error("follow-ups unavailable: %s", e)
            return None

    def _raise_follow_up(self) -> str | None:
        """The organ decides: one due follow-up, not on a conversation's first
        message, not when they are upset. The cortex only phrases it."""
        fu = self._my_follow_ups()
        a = getattr(self, "_appraisal", None)
        if fu is None or getattr(self, "_session_turns", 0) < 2 or (a is not None and a.sentiment < -0.3):
            return None
        it = fu.pick(getattr(self, "_session", "") or "")
        if it is None:
            return None
        fu.raised(it, getattr(self, "_session", "") or "")
        self._raising = it                     # the organ decided: this turn asks it
        from Memory_Drive.GraphMemory.provenance import relative_time
        self._say_thought(f"I meant to ask about {it['about']}")
        return render("workspace/follow_up", about=it["about"], ask=it["ask"],
                      when=relative_time(it["created"]) or "earlier")

    def _follow_ups(self, appraisal, user_text: str) -> None:
        """Settle what this message answers; keep what they say is still pending."""
        fu = self._my_follow_ups()
        if fu is None:
            return
        try:
            v = self._embed_turn(user_text)

            def sim(text):
                w = self._embed_turn(text)
                if v is None or w is None:
                    return 0.0
                return float(np.dot(v, w) / ((np.linalg.norm(v) * np.linalg.norm(w)) or 1.0))
            for it in fu.settle(sim, getattr(self, "_session", "") or ""):
                self._say_thought(f"they told me about {it['about']}")
            f = getattr(appraisal, "follow_up", None)
            if f and _ROUTINE.search(f[0]) and not _OUTCOME.search(f[0] + " " + f[1]):
                f = None                         # a routine plan, not something with an outcome to ask about
            if f:
                if fu.add(f[0], f[1], f[2]) is not None:
                    self._say_thought(f"I'll ask about {f[0]} later")
        except Exception as e:
            log.error("follow-ups failed: %s", e)

    def _apply_changes(self, appraisal, user_text: str = "") -> None:
        """15-D: what the person believed has changed ("I moved to Lagos"): the
        fact is replaced, and their memories of the old value are marked stale
        so ten old mentions cannot outvote the one new one. Only on the person's
        own word: a statement that says something changed, never a question or a
        passing remark ("long day at work")."""
        from Self_Drive.SelfModel.user_model import says_changed
        changes = getattr(appraisal, "changes", None) or []
        if not changes or getattr(appraisal, "intent", "") == "question":
            return
        if not says_changed(user_text):                # the cortex's own sense of contradiction is too noisy
            return
        for was, now in changes:
            try:
                old = self.user_model.replace(was, now) or was
                words = self.memory.storage.distinctive(self._person(), old, now)
                keep = self.memory.storage.distinctive(self._person(), now, old)     # what marks the new value
                n = self.memory.storage.mark_stale(self._person(), words, keep) if words else 0
                self._say_thought(f"that's changed: {now} (not {old})" + (f"; {n} old memories updated" if n else ""))
            except Exception as e:
                log.error("applying a change failed: %s", e)

    def _discreet(self, recalled: list[str]) -> list[str]:
        """What another person told Alpha (or what it worked out from that) does
        not come up in this person's conversation. Shared knowledge does."""
        if getattr(self, "people", None) is None or not recalled:
            return recalled
        try:
            meta = self.memory.storage.meta_for(list(recalled))
        except Exception:
            return recalled
        me = self._person()
        sure, fairly = self.people.confident(), self.people.fairly_sure()
        keep = []
        for r in recalled:
            m = meta.get(r)
            if m and m.get("source") in _PRIVATE_SOURCES:
                if m.get("person") not in ("", me):
                    continue                         # someone else's: never
                if not fairly or (m.get("origin") == "confided" and not sure):
                    continue                         # not sure enough it is them
            keep.append(r)
        if len(keep) < len(recalled):
            self._say_thought(f"keeping {len(recalled) - len(keep)} thing(s) other people told me to myself")
        return keep

    def begin_session(self, now: float | None = None) -> str:
        """Start a new conversation explicitly (the Proving Ground's sessions,
        which follow each other within seconds)."""
        now = clock.now() if now is None else now
        self._session, self._last_turn_at = f"s{int(now * 1000)}", now
        self._session_turns = 0
        if getattr(self, "people", None) is not None:
            self.people.begin()
            self._switch_person(self.people.current, keep_session=True)
        return self._session

    def _last_conversation(self, user_text: str, recalled: list[str]) -> list[str]:
        """A turn about the past ("what did we talk about last time?") brings in
        the gists of the previous conversation, from memory, not a guess."""
        self._from_last_talk = set()
        self._prev_session = None
        t = (user_text or "").lower()
        if not any(c in t for c in _PAST_CUES):
            return []
        try:
            prev = self.memory.storage.previous_session(getattr(self, "_session", "") or "",
                                                        SESSION_RECALL_K, self._person())
        except Exception as e:
            log.debug("previous conversation unavailable: %s", e)
            return []
        added = [o.content for o in prev if o.content not in recalled]
        self._from_last_talk = set(added)
        self._prev_session = prev[0].session if prev else None
        if added:
            self._say_thought("last time: " + "; ".join(added[:2]))
        return added

    def _render_memories(self, recalled: list[str]) -> str:
        """Each memory with where it came from and when (Phase 15-A)."""
        from Memory_Drive.GraphMemory.provenance import label
        try:
            meta = self.memory.storage.meta_for(list(recalled))
        except Exception:
            meta = {}
        now = clock.now()
        last = getattr(self, "_from_last_talk", set())
        prev = getattr(self, "_prev_session", None)
        lines = []
        for r in recalled:
            m = meta.get(r)
            from_last = r in last or (prev is not None and m is not None and m.get("session") == prev)
            tag = label(m, now, last_conversation=from_last)
            lines.append(f"- {tag} {r}" if tag else f"- {r}")
        return "\n".join(lines)

    def _teach_retriever(self, recalled: list[str]) -> None:
        """Phase 13: a turn whose recall paid off is a lesson for the learned
        retriever: from this turn, to the recalled memory closest to it."""
        head = getattr(self, "retriever", None)
        turn = getattr(self, "_turn_vec", None)
        if head is None or turn is None or not recalled:
            return
        try:
            best, best_sim = None, -2.0
            for text in recalled:
                v = self._embed_turn(text)
                if v is None or v.size != turn.size:
                    continue
                s = float(np.dot(v, turn) / max(np.linalg.norm(v) * np.linalg.norm(turn), 1e-12))
                if s > best_sim:
                    best, best_sim = v, s
            if best is not None:
                head.learn(turn, best)
        except Exception as e:
            log.error("retriever lesson failed: %s", e)

    # ---- concept encode / concept-spread recall ---------------------------
    def _seed_similar(self, concepts: list[str], k: int = SEED_SIMILAR_K,
                      floor: float = SEED_SIMILAR_FLOOR) -> None:
        """Semantic seeding edges for this turn's concepts (shared with reading)."""
        self.memory.seed_similar(concepts, k, floor)

    def _recall_concepts(self, user_text: str, k: int | None = None) -> list[str]:
        """Concept-spread recall: cue -> vector seeds -> spreading activation ->
        activation-gated concepts -> observations, re-ranked by recency + emotional
        congruence. Fail-soft to []. k: how many (RECALL_K unless the gate says deeper)."""
        k = RECALL_K if k is None else k
        self._recall_relevance = 0.0
        try:
            try:
                res = self.memory.recall(user_text, min_sim=RECALL_MIN_SIM)
            except TypeError:                # a memory without the similarity floor
                res = self.memory.recall(user_text)
        except Exception as e:
            log.error("concept recall failed: %s", e)
            self._last_recall_acts = []     # no stale activations for _reflect to train on
            self._last_recall_cands = []
            self._last_bridge_acts = []
            self._last_bridge_cands = []
            return []
        thr = self._recall_thr.value if self._recall_thr else 0.0
        # Bridged concepts (reached via is_a inference, not a direct seed) clear a
        # separate, higher-noise bar; direct concepts keep the existing recall gate.
        # With no ThresholdStore, _bridge_thr is None and bridged falls back to the
        # same `thr`/0.0 gate as direct concepts -- byte-identical to before this task.
        bthr = self._bridge_thr.value if getattr(self, "_bridge_thr", None) else thr
        concepts = []
        bridge_acts = []
        bridge_cands = []
        recall_cands = []
        for c in res.concepts:
            bridged = getattr(c, "bridged", False)
            (bridge_cands if bridged else recall_cands).append(c.activation)
            bar = bthr if bridged else thr
            if c.activation >= bar:
                concepts.append(c)
                if bridged:
                    bridge_acts.append(c.activation)
        # Remembered for predictive-usefulness learning in _reflect: the recall
        # threshold is credited/debited based on whether this turn's surfaced
        # activations actually paid off (see _reflect).
        self._last_recall_acts = [c.activation for c in concepts]
        self._last_recall_cands = recall_cands
        self._last_bridge_acts = bridge_acts
        self._last_bridge_cands = bridge_cands
        obs = res.observations
        sims = dict(zip(obs, getattr(res, "similarities", None) or []))
        scores = dict(zip(obs, getattr(res, "scores", None) or [])) or sims
        try:
            from Memory_Drive.Engine.memory_engine import rerank_by_recency_emotion
            obs = rerank_by_recency_emotion(res, self.affect, memory=self.memory,
                                            base=scores or None, weight=RECALL_CONTEXT_WEIGHT)
        except Exception:
            pass
        from Memory_Drive.GraphMemory.graph_memory import LEARNED, is_read
        try:
            sources = {t: m.get("source") for t, m in self.memory.storage.meta_for(list(obs)).items()}
        except Exception:
            sources = {}
        leaps = []
        spread = sorted((c for c in concepts if not getattr(c, "similarity", 0.0)),
                        key=lambda c: c.activation, reverse=True)       # reached by association only
        bridged_ids = [c.entity_id for c in spread]
        if bridged_ids and RECALL_BRIDGED > 0:
            try:
                for eid in bridged_ids:              # the most activated association first
                    for o in self.memory.storage.observations_for_entities([eid]):
                        if o.content not in obs and o.content not in leaps:
                            leaps.append(o.content)
                            break
                    if len(leaps) >= RECALL_BRIDGED:
                        break
            except Exception as e:
                log.debug("associative leap skipped: %s", e)
        asking = "?" in (user_text or "")
        picked, reads, dreams = [], 0, 0
        for o in obs:                        # lived memories first; reading cannot crowd them out
            if len(picked) >= k - len(leaps):
                break
            if sources.get(o) == "dream":    # imagined, not told: never the answer to a question
                if asking or dreams >= RECALL_MAX_DREAM:
                    continue
                dreams += 1
            elif sources.get(o) in LEARNED or is_read(o):
                if reads >= RECALL_MAX_READ:
                    continue
                reads += 1
            picked.append(o)
        picked += self._second_hop(user_text, picked, sources)
        picked += leaps                      # what came by association, not by matching words
        if sims:
            self._recall_relevance = max((sims.get(o, 0.0) for o in picked), default=0.0)
        return picked

    def _second_hop(self, user_text: str, picked: list[str], sources: dict) -> list[str]:
        """What answers only with two memories together: a name that came up in a
        recalled lived memory (where the sister lives) is a new cue for what was
        read about it (the river there). The cue itself never named it."""
        if RECALL_HOPS <= 0 or not hasattr(getattr(self.memory, "storage", None), "observations_naming"):
            return []
        from Memory_Drive.GraphMemory.graph_memory import LEARNED, is_read
        cue = (user_text or "").lower()
        out: list[str] = []
        try:
            for o in picked:
                if sources.get(o) in LEARNED or sources.get(o) == "dream" or is_read(o):
                    continue
                for m in re.finditer(r"[A-Za-z][A-Za-z'-]{3,}", o):
                    w = m.group(0)
                    if (m.start() == 0 or not w[0].isupper() or w.lower() in cue
                            or w.lower() in _STOPWORDS or w.lower() in _CENSOR_GENERIC):
                        continue
                    for hit in self.memory.storage.observations_naming(w, sources=tuple(LEARNED), limit=3):
                        if hit.content not in picked and hit.content not in out:
                            out.append(hit.content)
                            break
                    if len(out) >= RECALL_HOPS:
                        return out
        except Exception as e:
            log.debug("second hop skipped: %s", e)
        return out

    # ---- reasoning --------------------------------------------------------
    def _needs_reasoning(self, user_text: str) -> bool:
        """True when a turn looks like it needs working-through: a reasoning cue, or a
        genuinely multi-clause / long question. Greetings and small-talk return False."""
        t = (user_text or "").strip().lower()
        if len(t.split()) < REASON_MIN_WORDS:
            return False
        if any(cue in t for cue in _REASONING_CUES):
            return True
        return t.endswith("?") and (len(t.split()) >= REASON_LONG_QUESTION_WORDS
                                    or " and " in t or " or " in t)

    def _situation_bucket(self, user_text: str) -> str:
        """The kind of moment the reasoning policy learns about. With an
        appraisal it is what the turn is (intent and task, e.g. question:math),
        so "think first" is learned per kind of task; else a surface cue."""
        appraisal = getattr(self, "_appraisal", None)
        if appraisal is not None and not getattr(appraisal, "degraded", False):
            return f"{appraisal.intent}:{(appraisal.task_type or 'general').strip().lower()[:24]}"
        t = (user_text or "").strip().lower()
        for cue in _REASONING_CUES:
            if cue in t:
                return f"cue:{cue.strip()}"
        return "long_q" if t.endswith("?") else "plain"

    def _should_reason(self, user_text: str):
        """(decision, bucket). Heuristic is the prior; a learned arm overrides once a bucket
        has signal >= _LEARN_MIN."""
        bucket = self._situation_bucket(user_text)
        appraisal = getattr(self, "_appraisal", None)
        prior = (bool(appraisal.needs_reasoning) if appraisal is not None
                else self._needs_reasoning(user_text))
        if self.reasoning_policy is None:
            return prior, bucket
        try:
            r = self.reasoning_policy.bias(bucket, "reason")
            d = self.reasoning_policy.bias(bucket, "answer_directly")
        except Exception:
            return prior, bucket
        if max(r, d) < _LEARN_MIN:
            return prior, bucket
        return (r >= d), bucket

    def _reason(self, user_text, recalled, history) -> list[str]:
        """Reason toward an answer in a few short steps. Returns the steps (the caller
        narrates each as a thought). Fails soft to [] the caller then answers directly."""
        parts = []
        budget = int(REASON_PROMPT_CHARS)
        if recalled:
            mem = self._render_memories(recalled)[: budget // 2]
            parts.append("Relevant things you recall:\n" + mem)
            budget -= len(mem)
        if history and budget > 0:
            parts.append(history[-budget:])   # the latest turns matter most
        parts.append("Question:\n" + user_text)
        parts.append(msg("workspace/reasoning_steps"))
        try:
            raw = self.llm.ask("\n\n".join(parts), system=self._persona(),
                               max_tokens=REASON_MAX_TOKENS, temperature=REASON_TEMPERATURE)
        except Exception as e:
            log.error("reasoning pass failed: %s", e)
            return []
        steps = []
        for line in (raw or "").splitlines():
            s = line.strip().lstrip("-*0123456789.) ").strip()
            if s:
                steps.append(s)
            if len(steps) >= REASON_MAX_STEPS:
                break
        return steps

    # ---- integrate / respond ---------------------------------------------
    def _chat(self, messages, stop=None, stream=False, max_tokens=REPLY_MAX_TOKENS,
              temperature=REPLY_TEMPERATURE):
        """Send chat-role messages to the model. Prefers real per-turn chat/chat_stream
        (the actual bugfix no more feeding a chat model one giant completion-style
        blob); falls back to legacy ask/ask_stream, flattening messages into a system
        string + a plain prompt, so pre-chat FakeLLMs in older tests keep working.
        Real LocalLLM always exposes chat/chat_stream, so production never takes the
        fallback path."""
        on_token = (lambda t: self.narrate("reply_delta", t)) if stream else None
        # A reasoning model's chain-of-thought streams to its own channel so the
        # UI can show it live in the side panel, kept out of the reply bubble.
        on_think = (lambda t: self.narrate("reasoning", t)) if stream else None
        if stream and hasattr(self.llm, "chat_stream"):
            return self.llm.chat_stream(messages, max_tokens=max_tokens,
                                        temperature=temperature, stop=stop,
                                        on_token=on_token, on_think=on_think)
        if hasattr(self.llm, "chat"):
            return self.llm.chat(messages, max_tokens=max_tokens,
                                 temperature=temperature, stop=stop)
        system, prompt = _flatten_messages(messages)
        if stream and hasattr(self.llm, "ask_stream"):
            return self.llm.ask_stream(prompt, system=system, on_token=on_token,
                                       max_tokens=max_tokens, temperature=temperature)
        return self.llm.ask(prompt, system=system, max_tokens=max_tokens,
                            temperature=temperature)

    def _respond(self, user_text: str, recalled: list[str], confidence=None) -> str:
        system = self._persona()
        if confidence is not None and self.self_model is not None:
            hint = self.self_model.hedging_hint(confidence)
            if hint:
                system = (system + "\n\n" + hint) if system else hint

        context_bits = []
        people = getattr(self, "people", None)
        if people is not None:
            r = getattr(self, "_recognition", None)
            who = people.people.get(people.current or "")
            if who is not None and who.name:
                sure = "you are sure" if (r is None or r.p >= 0.9) else "you think so"
                context_bits.append(render("workspace/talking_with", name=who.name, sure=sure))
            elif len(people.people) > 1:
                context_bits.append(msg("workspace/talking_with_stranger"))
            known = people.directory()
            if known:
                context_bits.append(render("workspace/people_known", people="; ".join(known)))
            if r is not None and r.ask:
                context_bits.append(msg("workspace/ask_who"))
        line = self._raise_follow_up()
        if line:
            context_bits.append(line)
        if self.user_model is not None and (people is None or people.fairly_sure()):
            vol = getattr(self, "volatility", None)
            you = (self.user_model.summary(uncertain=vol.high, changed_at=vol.risen_at)
                   if vol is not None else self.user_model.summary())
            if you:
                # summary() carries its own soft, don't-recite framing; passed through
                # as-is so the model treats it as a loose impression, not a dossier.
                context_bits.append(you)
        if recalled:
            # Provenance, not just content: say these are memories of this person
            # (their facts are theirs, not Alpha's) and that they may answer the
            # question. "Don't quote them" made the cortex ignore a recalled fact.
            context_bits.append(msg("workspace/memory_header") + "\n" + self._render_memories(recalled))

        appraisal = getattr(self, "_appraisal", None)
        if appraisal is not None and appraisal.emotion:
            # theory of mind: how the person seems, read from their words
            context_bits.append(render("workspace/their_feeling", emotion=appraisal.emotion))

        do_reason, _bucket = self._should_reason(user_text)
        self._reasoning_choice = (_bucket, "reason" if do_reason else "answer_directly")
        if do_reason:
            reasoning = self._reason(user_text, recalled, self.working.as_context())
            for step in reasoning:
                self._say_thought(step)          # visible in the thought-stream
            if reasoning:
                context_bits.append(msg("workspace/reasoning_header") + "\n"
                                    + "\n".join(f"- {s}" for s in reasoning))

        # Real chat turns, not one completion-style blob: persona/rules as system,
        # recalled/reasoning as a second system context note, working history as
        # alternating user/assistant turns, and the current message as the final
        # user turn no "Alpha:" cue anywhere for the model to script off of.
        messages = [{"role": "system", "content": system or "You are Alpha."}]
        if context_bits:
            messages.append({"role": "system", "content": "\n\n".join(context_bits)})
        messages.extend(self.working.as_messages())
        # process() already adds this turn to working memory before calling
        # _respond, so as_messages() above may already end with this exact
        # user turn only append it if it isn't already the trailing message,
        # otherwise the model sees the same turn twice, back to back, on every
        # real production turn (task 2 review, Finding 2).
        if not (messages and messages[-1]["role"] == "user"
                and messages[-1]["content"] == user_text):
            messages.append({"role": "user", "content": user_text})

        name = getattr(self.identity, "name", "Alpha") if self.identity else "Alpha"
        stop = ["\nUser:", "\nAlpha:", f"\n{name}:"]
        try:
            from Language_Drive.LLMRunner.llm import budget_messages
            messages = budget_messages(messages, max_tokens=PROMPT_TOKEN_BUDGET)
        except Exception:
            pass

        charged = self.simulator is not None and self._feeling() in _HIGH_AROUSAL
        from .censor import ENABLED as CENSOR_ON
        self._raising = getattr(self, "_raising", None)
        try:
            if getattr(self, "censor", False) and CENSOR_ON:
                reply = self._censored_reply(user_text, messages, stop, charged)
            elif charged:
                reply = self._checked_reply(user_text, messages, stop)
            else:
                reply = self._chat(messages, stop, stream=True)
            reply = (reply or "").strip()
        except Exception as e:
            log.error("LLM response failed: %s", e)
            reply = ""
        reply = self._carry_out_follow_up(reply)
        return reply or _FAILED_REPLY  # never empty

    def _carry_out_follow_up(self, reply: str) -> str:
        """The follow-up organ decided to ask this turn: if the cortex left it
        out, Alpha asks it anyway (the decision is acted on, not just suggested)."""
        it, self._raising = getattr(self, "_raising", None), None
        if not it or not reply:
            return reply
        words = [w for w in re.findall(r"[A-Za-z]{4,}", it["about"]) if w.lower() not in _STOPWORDS]
        if any(re.search(rf"\b{re.escape(w)}", reply, re.IGNORECASE) for w in words):
            return reply
        ask = it["ask"].strip()
        self.narrate("reply_delta", " " + ask)
        return f"{reply} {ask}"

    def _censored_reply(self, user_text: str, messages: list, stop, charged: bool) -> str:
        """Inhibitory control: the reply is drafted silently and checked (a
        leak of someone else's confidence, an old value stated as current, a
        promise Alpha cannot keep). A vetoed draft is redrafted once with the
        reason; if it still fails, the offending sentences are cut. Only then
        does it go out."""
        from .censor import check, cut, explain
        draft = (self._chat(messages, stop, stream=False) or "").strip()
        if charged and draft and self.simulator is not None:
            try:
                note = self.simulator.consequence_check(user_text, draft, self.llm)
            except Exception as e:
                log.error("consequence check failed: %s", e)
                note = None
            if note:
                self._say_thought(f"(imagining how that lands) {note}")
                revised = list(messages)
                revised.insert(-1, {"role": "system", "content": render("workspace/rethink", note=note)})
                draft = (self._chat(revised, stop, stream=False) or "").strip() or draft
        kw = self._censor_inputs(user_text)
        problems = check(draft, **kw) if draft else []
        if problems:
            why = explain(problems)
            self._say_thought(f"(stopping myself) {why}")
            revised = list(messages)
            revised.insert(-1, {"role": "system", "content": render("workspace/censor_redraft", why=why)})
            second = (self._chat(revised, stop, stream=False) or "").strip()
            again = check(second, **kw) if second else problems
            if second and all(kind == "stale" for kind, _ in again):
                # an old value named once is not worth refusing to answer
                draft = (cut(second, again) or second) if again else second
            else:
                draft = second if second and not again else (cut(second or draft, again)
                                                             or msg("workspace/censor_fallback"))
            self._censored = problems
        else:
            self._censored = []
        if draft:
            self.narrate("reply_delta", draft)
        return draft

    def _censor_inputs(self, user_text: str) -> dict:
        """What the censor checks against: words that mark other people's
        confidences, what this person said lately, and this person's old values."""
        import re as _re
        heard = " ".join([user_text] + [t.text for t in getattr(self.working, "_turns", []) if t.role == "user"])
        private: set = set()
        people = getattr(self, "people", None)
        organs = getattr(self, "person_organs", None)
        me = self._person()
        if people is not None and organs is not None:
            mine = " ".join(self.user_model.beliefs()).lower() if self.user_model is not None else ""
            for pid in people.people:
                if pid == me:
                    continue
                try:
                    texts = organs(pid)[0].beliefs()
                    rows = self.memory.storage.conn.execute(
                        "SELECT content FROM observations WHERE person=? AND origin='confided'", (pid,)).fetchall()
                    texts += [r[0] for r in rows]
                except Exception:
                    continue
                for t in texts:
                    for w in _re.findall(r"[A-Za-z][A-Za-z'-]{3,}", t):
                        if (w[0].isupper() or len(w) >= 5) and w.lower() not in _STOPWORDS \
                                and w.lower() not in _CENSOR_GENERIC and w.lower() not in mine:
                            private.add(w)
        old: set = set()
        if self.user_model is not None and hasattr(self.user_model, "past"):
            now_text = " ".join(self.user_model.beliefs()).lower()
            for p in self.user_model.past():
                # only the value itself (a name, a place, a number), never the
                # words around it: "town", "more", "don't" from "I don't live in
                # that town any more" vetoed every answer that said "town"
                for m in _re.finditer(r"[A-Za-z][A-Za-z'-]{3,}|\d+", p.get("text", "")):
                    w = m.group(0)
                    valued = w.isdigit() or (w[0].isupper() and m.start() > 0)
                    if (valued and w.lower() not in now_text and w.lower() not in _STOPWORDS
                            and w.lower() not in _CENSOR_GENERIC):
                        old.add(w)
        return {"private_words": sorted(private), "heard": heard, "old_values": sorted(old)}

    def _checked_reply(self, user_text: str, messages: list, stop) -> str:
        """Conflict monitoring before speaking (anterior cingulate): on a charged
        turn the reply is drafted silently, imagined landing, and redrafted once
        if that shows a problem. Only then does it go out."""
        draft = (self._chat(messages, stop, stream=False) or "").strip()
        note = None
        if draft:
            try:
                note = self.simulator.consequence_check(user_text, draft, self.llm)
            except Exception as e:
                log.error("consequence check failed: %s", e)
        if note:
            self._say_thought(f"(imagining how that lands) {note}")
            revised = list(messages)
            revised.insert(-1, {"role": "system", "content": render("workspace/rethink", note=note)})
            return self._chat(revised, stop, stream=True)
        if draft:
            self.narrate("reply_delta", draft)
        return draft

    def _persona(self):
        base = None
        if self.identity is not None:
            try:
                base = self.identity.system_prompt()
            except Exception:
                base = None
        feeling = self._feeling()
        if base and feeling:
            base += "\n\n" + render("workspace/mood", feeling=feeling)
        if base:
            return base + "\n\n" + _CONVERSATION_RULES
        return _CONVERSATION_RULES

    def _feeling(self):
        if self.affect is None:
            return None
        try:
            return self.affect.emotion()
        except Exception:
            return None

    def _gist(self, user_text, reply, feeling):
        """One short third-person gist of the exchange what it was ABOUT, not its words.
        Fails soft to a stripped, non-dialogue summary (never the [user]/[alpha] markers)."""
        if len(user_text) + len(reply or "") < int(GIST_MIN_CHARS):
            felt = f" (felt {feeling})" if feeling else ""
            return f"{user_text} {reply}{felt}".strip()
        prompt = render("workspace/gist", user=user_text, reply=reply)
        try:
            g = self.llm.ask(prompt, system=None, max_tokens=GIST_MAX_TOKENS,
                             temperature=GIST_TEMPERATURE)
            g = (g or "").strip()
            if g:
                return g.splitlines()[0].strip()
        except Exception as e:
            log.error("gist failed: %s", e)
        felt = f" (felt {feeling})" if feeling else ""
        return f"{user_text} {reply}{felt}"

    def _track_volatility(self, surprise: float) -> None:
        """Phase 11: feed the noradrenaline monitor; on a rise, hold what is known
        loosely; while high, the predictor learns faster (next turn)."""
        vol = getattr(self, "volatility", None)
        if vol is None:
            return
        try:
            was = vol.high
            vol.update(surprise)
            vol.save()
            if vol.high and not was:
                self._say_thought("something changed: holding what I know loosely")
            if self.predictor is not None and hasattr(self.predictor, "eta_scale"):
                self.predictor.eta_scale = 1.0 + VOL_LEARN_GAIN * vol.level
        except Exception as e:
            log.error("volatility update failed: %s", e)

    def _learning_progress(self, surprise, appraisal):
        """Phase 11: (subject, interest) of the topic Alpha is learning most, or
        None when there is no progress organ (or no surprise this turn)."""
        lp = getattr(self, "progress", None)
        if lp is None or surprise is None:
            return None
        try:
            lp.observe(getattr(self.predictor, "last_topic", -1), surprise, appraisal.concepts)
            lp.save()
            if not lp.topics:
                return None                      # no topics to learn about: the novelty rule stands
            aversion = getattr(self, "aversion", None)
            best = lp.best(exclude=aversion.feared if aversion is not None else None)
            return best if best is not None else ("", 0.0)
        except Exception as e:
            log.error("learning progress failed: %s", e)
            return None

    def _check_beliefs(self) -> None:
        """Phase 11: a turn that breaks a belief about the speaker jolts volatility
        before the reply, so Alpha already holds its picture of them loosely."""
        vol = getattr(self, "volatility", None)
        appraisal = getattr(self, "_appraisal", None)
        if vol is None or appraisal is None:
            return
        try:
            c = float(getattr(appraisal, "contradicts", 0.0) or 0.0)
            if c >= VOL_BELIEF_MIN:
                was = vol.high
                vol.jolt(c)
                vol.save()
                if vol.high and not was:
                    self._say_thought("that doesn't fit what I know about them: holding it loosely")
        except Exception as e:
            log.error("belief check failed: %s", e)

    def _brace(self) -> None:
        """Phase 11: a topic that hurt before comes back: wary before replying."""
        aversion = getattr(self, "aversion", None)
        appraisal = getattr(self, "_appraisal", None)
        self._turn_fear = None
        if aversion is None or appraisal is None or self.affect is None:
            return
        try:
            f = self._turn_fear = aversion.fear(appraisal.concepts)
            if f > 0:
                self.affect.shift(-FEAR_VALENCE * f, FEAR_AROUSAL * f)
                worst = max(appraisal.concepts, key=lambda c: aversion.fear([c]))
                self._say_thought(f"wary about {worst}")
        except Exception as e:
            log.error("aversion brace failed: %s", e)

    # ---- reflect / encode -------------------------------------------------
    def _reflect(self, user_text: str, reply: str, recalled: list[str],
                 cues: list[str]) -> None:
        feeling = self._feeling()
        # getattr guard: some tests construct a GlobalWorkspace via __new__(),
        # bypassing __init__ and never setting _appraisal fail soft to None
        # rather than crash, exactly like every other optional collaborator here.
        appraisal = getattr(self, "_appraisal", None)

        # Plastic organ first: predict prev->now, learn, surface the surprise.
        # Runs before salience so the learned signal can gate encoding.
        learned_surprise = None
        if self.predictor is not None:
            try:
                cue = self._embed_turn(user_text)
                if cue is not None:
                    if self._last_cue is not None:
                        ctx = self._predictor_context()
                        learned_surprise = (self.predictor.learn(self._last_cue, cue, context=ctx)
                                            if ctx is not None
                                            else self.predictor.learn(self._last_cue, cue))
                        if learned_surprise is not None:
                            self._say_thought(f"surprise {learned_surprise:.2f}")
                            self._track_volatility(learned_surprise)
                    self._last_cue = self._next_cue(cue, reply)
                    self._last_ctx = (self._mind_state(), clock.now())
                    try:
                        self.predictor.save()
                    except Exception:
                        pass
            except Exception as e:
                log.error("predictor step failed: %s", e)
                learned_surprise = None
        # What feeling, encoding and drives respond to: surprise beyond its usual
        # level. A surprise that is always about 0.94 is no news (adaptation).
        unexpected = self._unexpected(learned_surprise)

        try:
            if appraisal is not None:
                encode_thr = getattr(self, "_encode_thr", None)
                sal = self.salience.assess(user_text, recalled, feeling,
                                           surprise=unexpected,
                                           worth_remembering=appraisal.worth_remembering,
                                           encode_threshold=(encode_thr.value
                                                             if encode_thr is not None else None))
            else:
                sal = self.salience.assess(user_text, recalled, feeling,
                                           surprise=unexpected)
        except Exception as e:
            log.error("salience failed: %s", e)
            sal = None
        if sal is not None and sal.worth_encoding and reply != _FAILED_REPLY:
            try:
                val = getattr(self.affect, "valence", None) if self.affect is not None else None
                aro = getattr(self.affect, "arousal", None) if self.affect is not None else None
                # THE SEAM: once an appraiser is wired, live encoding stores the
                # turn under its APPRAISED concepts (e.g. "math"), not the raw
                # keyword cues -- that's what lets a later, textually-unrelated
                # turn find it via concept-spread recall (falls back to cues
                # only if the appraiser produced no concepts this turn). With
                # appraiser=None this is byte-identical to before: mentions=cues.
                mentions = ((appraisal.concepts or cues) if appraisal is not None
                           else cues)
                gist = self._gist(user_text, reply, feeling)
                try:
                    from Self_Drive.SelfModel.people import confided
                    oid = self.episodic.encode(user_text, reply, feeling, mentions=mentions,
                                               valence=val, arousal=aro, gist=gist, person=self._person(),
                                               session=getattr(self, "_session", None) or "")
                    if confided(user_text) and oid is not None:      # said in confidence: marked so
                        self.memory.storage.set_provenance(oid, origin="confided")
                        self.memory.storage.conn.commit()
                except TypeError:            # an episodic store without provenance
                    self.episodic.encode(user_text, reply, feeling, mentions=mentions,
                                         valence=val, arousal=aro, gist=gist)
                if appraisal is not None:
                    self._seed_similar(appraisal.concepts)   # semantic seeding edges
                self.memory.checkpoint()
                self._say_thought(f"remembering this ({sal.reason})")
            except Exception as e:
                log.error("encode failed: %s", e)

        if self.user_model is not None:
            try:
                if appraisal is not None:
                    self.user_model.note(user_text, facts=appraisal.salient_facts)
                    self._apply_changes(appraisal, user_text)
                    self._follow_ups(appraisal, user_text)
                else:
                    self.user_model.note(user_text)
            except Exception as e:
                log.error("user model note failed: %s", e)
        if self.self_model is not None:
            try:
                self.self_model.record(self._confidence(recalled, feeling))
            except Exception as e:
                log.error("self model record failed: %s", e)

        if self.affect is not None:
            try:
                novelty = unexpected if unexpected is not None \
                    else (NOVELTY_NO_RECALL if not recalled else NOVELTY_RECALLED)
                # The appraised sentiment reads tone far better than the lexical
                # scorer (which gives harsh abuse -0.3). It is an outcome; the
                # prediction error is that outcome minus what was expected.
                outcome = (appraisal.sentiment if appraisal is not None
                           else _valence(user_text))
                exp = getattr(self, "expectations", None)
                rpe = exp.rpe(outcome) if exp is not None else outcome
                vol = getattr(self, "volatility", None)
                new_feeling = (self.affect.update(surprise=novelty, rpe=rpe, alert=VOL_AROUSAL * vol.level)
                               if vol is not None else self.affect.update(surprise=novelty, rpe=rpe))
                self.narrate("feeling", new_feeling)
            except Exception as e:
                log.error("affect update failed: %s", e)
        if getattr(self, "aversion", None) is not None and appraisal is not None:
            try:
                self.aversion.observe(appraisal.concepts, appraisal.sentiment)
                self.aversion.save()
            except Exception as e:
                log.error("aversion observe failed: %s", e)

        if self.drives is not None:
            try:
                novelty = unexpected if unexpected is not None \
                    else (NOVELTY_NO_RECALL if not recalled else NOVELTY_RECALLED)
                subject = cues[0] if cues else ""
                if appraisal is not None:
                    # THE SEAM: only on an appraiser-wired turn does drives get
                    # an appraised concept (preferred over the raw keyword
                    # token) and a per-turn homeostatic decay -- with
                    # appraiser=None this stays the exact call it always was.
                    concept = appraisal.concepts[0] if appraisal.concepts else None
                    best = self._learning_progress(learned_surprise, appraisal)
                    if best is not None:
                        self.drives.observe(novelty, interacted=True, subject=subject, concept=concept,
                                            interest=best[1], interest_subject=best[0])
                    else:
                        self.drives.observe(novelty, interacted=True, subject=subject,
                                            concept=concept)
                    try:
                        self.drives.decay_step()
                    except Exception as e:
                        log.error("drives decay_step failed: %s", e)
                else:
                    self.drives.observe(novelty, interacted=True, subject=subject)
            except Exception as e:
                log.error("drives observe failed: %s", e)

        # Credit for the PREVIOUS reply: this message is the user's reaction to it.
        self._judge_previous_reply(appraisal, user_text)

        # ---- predictive-usefulness threshold learning -----------------------
        # THE SEAM: every line below is guarded on the relevant threshold AND
        # appraisal being present, so with appraiser=None/thresholds=None this
        # whole block is a no-op and _reflect stays byte-identical to before.
        # getattr guards (as above) protect the __new__-bypass test instances.
        prev_surprise = getattr(self, "_prev_surprise", 1.0)
        recall_thr = getattr(self, "_recall_thr", None)
        encode_thr = getattr(self, "_encode_thr", None)
        # `appraisal.relevance` is computed in process() against recalled=[]
        # (recall hasn't run yet at that point in the turn), so it is
        # permanently 0.0 and unusable as a usefulness signal here. Recompute
        # relevance against THIS turn's ACTUAL recalled context instead --
        # fail-soft to 0.0, exactly like Appraiser.relevance/_relevance already
        # are, so a bad embed/appraiser here never breaks the turn.
        turn_relevance = 0.0
        if appraisal is not None and self.appraiser is not None:
            try:
                turn_relevance = self.appraiser.relevance(user_text, recalled)
            except Exception as e:
                log.error("turn relevance recompute failed: %s", e)
                turn_relevance = 0.0
        if appraisal is not None and turn_relevance >= USEFUL_RELEVANCE:
            self._teach_retriever(recalled)
        # This reply waits for the user's next message to be judged (recall
        # threshold, reasoning choice): that message is the outcome, this one is
        # what the reply answered. Credit goes to the turn that earned it.
        self._pending = {
            "ts": clock.now(),
            "relevance": turn_relevance,
            "recall_cands": list(getattr(self, "_last_recall_cands", []) or []),
            "reasoning": self._reasoning_choice,
            "confidence": self._confidence(recalled, feeling),
        } if reply != _FAILED_REPLY else None
        bridge_thr = getattr(self, "_bridge_thr", None)
        if bridge_thr is not None and appraisal is not None:
            # Bridged (cross-episode, is_a-inferred) concepts are credited on
            # relevance alone -- same rule as recall's relevance leg, without the
            # surprise-drop requirement (bridged concepts are noisier evidence).
            # Every candidate is observed, not just the survivors: a useful one
            # below the bar is the only evidence that can pull the bar down.
            for a in getattr(self, "_last_bridge_cands", []):
                try:
                    bridge_thr.observe(sample=a, useful=(turn_relevance >= USEFUL_RELEVANCE))
                except Exception as e:
                    log.error("bridge threshold observe failed: %s", e)
        if encode_thr is not None and appraisal is not None:
            try:
                high_arousal = feeling in _HIGH_AROUSAL
                encode_thr.observe(
                    sample=appraisal.worth_remembering,
                    useful=(turn_relevance >= USEFUL_RELEVANCE
                            or abs(appraisal.sentiment) >= ENCODE_SENTIMENT
                            or high_arousal))
            except Exception as e:
                log.error("encode threshold observe failed: %s", e)
        if learned_surprise is not None:
            self._prev_surprise = learned_surprise
        if getattr(self, "thresholds", None) is not None:
            try:
                self.thresholds.save()
            except Exception:
                pass
        self._record_turn(user_text, learned_surprise, recalled, turn_relevance,
                          prev_surprise, appraisal)

    def _unexpected(self, surprise):
        """Surprise relative to its usual level (0..1), or None without one."""
        self._turn_unexpected = None
        if surprise is None:
            return None
        exp = getattr(self, "expectations", None)
        if exp is None:
            return surprise
        try:
            self._turn_unexpected = exp.unexpected(surprise)
            exp.save()
            return self._turn_unexpected
        except Exception as e:
            log.error("unexpected-surprise failed: %s", e)
            return surprise

    def _judge_previous_reply(self, appraisal, user_text) -> None:
        """Temporal credit assignment: the user's message now is the outcome of
        Alpha's last reply. Its recall is credited (recall threshold) if what came
        to mind fitted AND the user did not react badly; its reasoning choice is
        rewarded by that reaction against what Alpha expected."""
        pending, self._pending = getattr(self, "_pending", None), None
        if not pending or clock.now() - pending["ts"] > REACTION_GAP_S:
            return
        reaction = appraisal.sentiment if appraisal is not None else _valence(user_text)
        recall_thr = getattr(self, "_recall_thr", None)
        if recall_thr is not None and appraisal is not None:
            useful = pending["relevance"] >= USEFUL_RELEVANCE and reaction >= REACTION_MIN
            for c in pending["recall_cands"]:
                try:
                    recall_thr.observe(sample=c, useful=useful)
                except Exception as e:
                    log.error("recall threshold observe failed: %s", e)
        if self.reasoning_policy is not None and pending["reasoning"] is not None:
            try:
                bucket, arm = pending["reasoning"]
                reward = self._reward.evaluate(reaction, confidence=pending["confidence"])
                self.reasoning_policy.reinforce(bucket, arm, reward)
            except Exception as e:
                log.error("reasoning reinforce failed: %s", e)

    def _record_turn(self, user_text, learned_surprise, recalled, turn_relevance,
                     prev_surprise, appraisal) -> None:
        """One telemetry row per turn: the internal signals the Proving Ground
        and the console chart. A no-op unless telemetry is configured. The
        user's line is kept (local only) so the predictive organ can be
        re-evaluated offline on the real conversation sequence."""
        try:
            fields = {
                "user": user_text,
                "surprise": learned_surprise,
                "recalled": len(recalled or []),
                "recall_acts": list(getattr(self, "_last_recall_acts", []) or []),
                "bridge_acts": list(getattr(self, "_last_bridge_acts", []) or []),
                "relevance": turn_relevance,
                "useful": (bool(turn_relevance >= USEFUL_RELEVANCE) if appraisal is not None else None),
                "unexpected": getattr(self, "_turn_unexpected", None),
            }
            stats = getattr(self.predictor, "last_stats", None) if self.predictor else None
            if isinstance(stats, dict):
                fields["pc"] = dict(stats)
                aw = getattr(self.predictor, "anchor_weight", None)
                if aw is not None:
                    fields["pc"]["anchor"] = aw
            for name in ("_encode_thr", "_recall_thr", "_bridge_thr"):
                thr = getattr(self, name, None)
                if thr is not None:
                    fields["thr_" + name.strip("_").replace("_thr", "")] = thr.value
            if self.affect is not None:
                fields["valence"] = getattr(self.affect, "valence", None)
                fields["arousal"] = getattr(self.affect, "arousal", None)
            if self.drives is not None and hasattr(self.drives, "to_dict"):
                fields["drives"] = self.drives.to_dict().get("levels")
            if self.affect is not None:
                fields["mood"] = getattr(self.affect, "mood", None)
                try:
                    fields["emotion"] = self.affect.emotion()
                except Exception:
                    pass
            vol = getattr(self, "volatility", None)
            if vol is not None:
                fields["volatility"] = vol.level
            lp = getattr(self, "progress", None)
            if lp is not None:
                aversion = getattr(self, "aversion", None)
                best = lp.best(exclude=aversion.feared if aversion is not None else None)
                if best:
                    fields["interest_subject"], fields["interest"] = best
            if appraisal is not None:
                fields["intent"], fields["sentiment"] = appraisal.intent, appraisal.sentiment
                fields["contradicts"] = getattr(appraisal, "contradicts", 0.0)
                if getattr(self, "_turn_fear", None) is not None:
                    fields["fear"] = self._turn_fear          # felt during the turn, before it weakened
            if getattr(self, "people", None) is not None:
                fields["person"] = self.people.name_of(self.people.current)
                r = getattr(self, "_recognition", None)
                fields["person_p"] = r.p if r is not None else None
            telemetry.record("turn", **fields)
        except Exception as e:
            log.error("turn telemetry failed: %s", e)

    def _next_cue(self, user_vec, reply: str):
        """What the organ predicts the NEXT turn from. A reply-aware organ (its
        cue is twice the embedding width) gets this turn AND Alpha's reply,
        since the next turn answers the reply; any other organ gets the turn
        alone, exactly as before. A failed reply contributes zeros."""
        width = getattr(self.predictor, "cue_dim", None)
        if width != 2 * user_vec.size:
            return user_vec
        rv = self._embed_turn(reply) if reply and reply != _FAILED_REPLY else None
        if rv is None or rv.size != user_vec.size:
            rv = np.zeros_like(user_vec)
        return np.concatenate([user_vec, rv]).astype(np.float32)

    def _mind_state(self) -> list[float]:
        """Drive levels (sorted by name), then valence and arousal; 0 when absent."""
        out = []
        try:
            levels = self.drives.to_dict().get("levels", {}) if self.drives is not None else {}
            out += [float(levels[k]) for k in sorted(levels)]
        except Exception:
            pass
        for name in ("valence", "arousal"):
            try:
                out.append(float(getattr(self.affect, name, 0.0) or 0.0))
            except Exception:
                out.append(0.0)
        return out

    def _predictor_context(self):
        """Context for a context-aware organ: the mind's state when the last
        turn was made, plus how long the user took to answer (log-scaled to
        0..1 over a day). None for organs that take no context."""
        if not getattr(self.predictor, "context_dim", 0) or self._last_ctx is None:
            return None
        state, t0 = self._last_ctx
        gap = max(0.0, clock.now() - t0)
        return state + [min(1.0, math.log1p(gap) / math.log1p(PC_GAP_SCALE_S))]

    def _embed_turn(self, text: str):
        """Embed a turn into the organ's cue space; None on any failure."""
        try:
            emb = self.memory.embedder.embed(text)
        except Exception as e:
            log.error("turn embed failed: %s", e)
            return None
        v = np.asarray(emb, dtype=np.float32).ravel()
        return v if v.size and np.all(np.isfinite(v)) else None

    # ---- narration --------------------------------------------------------
    def _say_thought(self, text: str) -> None:
        try:
            self.narrate("thought", text)
        except Exception:
            pass

    # ---- curiosity / spontaneity -------------------------------------------
    def _maybe_wonder(self, reply: str) -> str:
        """If this turn sparked genuine curiosity, append a brief, specific wondering —
        Alpha's reflex to a novel thing, in the same breath. Cooldown-gated inside the
        DriveSystem so it isn't every turn. With an inquiry queue wired, the wonder is
        also kept as a question to look up. Fails soft."""
        if self.drives is None:
            return reply
        imp = self.drives.reflex()
        if imp is None:
            self._note_curiosity(getattr(self.drives, "spark_subject", None))
            return reply
        subject = getattr(imp, "subject", "")
        try:
            follow = self.llm.ask(imp.seed, system=self._persona(), max_tokens=FOLLOWUP_MAX_TOKENS,
                                   temperature=FOLLOWUP_TEMPERATURE)
            follow = (follow or "").strip()
        except Exception as e:
            log.error("curiosity follow-up failed: %s", e)
            self._note_curiosity(subject)
            return reply
        if not follow or _too_similar(follow, reply) or _echoes_persona(follow, self.identity):
            self._note_curiosity(subject)
            return reply  # no stray / repeated / persona-reciting second line
        self._say_thought(f"(curious) {follow}")
        self._note_curiosity(subject, follow, awaiting=True)
        return f"{reply}\n\n{follow}"

    def _note_curiosity(self, subject, question=None, awaiting=False):
        """Keep a wonder as a question to look up (Phase 8b). No-op without a queue."""
        if self.inquiry is None or not subject:
            return
        try:
            self.inquiry.curious(subject, question, awaiting=awaiting)
        except Exception as e:
            log.error("inquiry note failed: %s", e)

    def self_initiate(self, seed: str) -> str:
        """Compose a self-initiated line from an impulse seed, in persona and aware of
        recent dialogue, without treating the seed as a user utterance. Adds only
        Alpha's line to working memory. Fails soft to ''."""
        system = self._persona()
        messages = [{"role": "system", "content": system or "You are Alpha."}]
        messages.extend(self.working.as_messages())
        messages.append({"role": "user", "content": seed})

        name = getattr(self.identity, "name", "Alpha") if self.identity else "Alpha"
        stop = ["\nUser:", "\nAlpha:", f"\n{name}:"]
        try:
            from Language_Drive.LLMRunner.llm import budget_messages
            messages = budget_messages(messages, max_tokens=PROMPT_TOKEN_BUDGET)
        except Exception:
            pass

        try:
            line = self._chat(messages, stop, stream=False, max_tokens=INITIATE_MAX_TOKENS,
                              temperature=INITIATE_TEMPERATURE)
            line = (line or "").strip()
        except Exception as e:
            log.error("self_initiate failed: %s", e)
            return ""
        if line:
            self.working.add("alpha", line)
        return line
