"""Alpha a local, brain-inspired synthetic mind (headless core).

The intelligence lives in the standalone packages (GraphMemory, CognitiveLoop,
WorldModel, LLMRunner) and is wired into the Brain class via mind.py. The
interface is Main.py (a terminal conversation); this module never depends on it.
"""
# This is Alpha is the optical part for the brain simulation system. it is the one stop solution for Ai memory simulation it is one of the the most advanced memory simulation pat.h 
import logging
import random
import re
import os
import asyncio

# Load llama_cpp's native library BEFORE openvox. openvox pulls in torch, whose
# bundled runtime DLLs otherwise shadow a dependency of llama.dll and break its
# load with WinError 127 ("specified procedure could not be found"). Importing
# llama_cpp first wins the DLL search order so the local model still loads.
# this is only needed on Windows; Linux and MacOS don't have this DLL search order issue.
try:
    import llama_cpp  # noqa: F401
except Exception:
    pass

from openvox.tts import TTSEngine
from openvox.stt import STTEngine

import warnings
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=UserWarning, module="comtypes")

import threading
import time

from Core.paths import state_path, config_path, log_path, state_dir, library_dir
from Core.system_msg import msg, render
from Core import clock, telemetry, statelock
from Core.config import setting

# ---- settings (.env) ----------------------------------------------------------
TTS_VOICE = setting("ALPHA_TTS_VOICE", "af_heart",
                    "OpenVox voice (built-in name or .ovx profile path) when tts_settings.json names none.")
TTS_SPEED = setting("ALPHA_TTS_SPEED", 0.0,
                    "Speaking-rate multiplier when tts_settings.json names none; 0 = engine default.")
STT_MODEL_DEFAULT = setting("ALPHA_STT_DEFAULT_MODEL", "distil-large-v3",
                            "Speech model when stt_settings.json names none (tiny|base|small|distil-large-v3|large-v3).")
STT_LANGUAGE = setting("ALPHA_STT_LANGUAGE", "en", "Speech recognition language.")
LOOKUP_SOURCE = setting("ALPHA_LOOKUP_SOURCE", "browser",
                        "Where Alpha looks things up by itself: browser (the whole web, in its own browser) or wikipedia.")


def _browser_searcher():
    """Alpha's own lookups through its own browser: search results over HTTP (quick, never blocked as a robot), the
    browser's search page when that finds nothing, and each page read in the browser. None when there is no browser
    and no way to search, so the caller falls back to Wikipedia."""
    try:
        from Alpha_Code.instruments.pilot import Pilot, find_browser, http_search
        from Memory_Drive.Reading.web import BrowserSearcher
    except Exception:
        return None
    from Core.paths import state_dir
    home = os.environ.get("ALPHA_CODE_HOME") or os.path.join(state_dir(), "alpha_code")
    has_browser = bool(find_browser())

    def rows(query):
        found = http_search(query)
        if found or not has_browser:
            return found
        p = Pilot.get(home)
        p.search(query)
        return p._results()

    def read(url):
        if has_browser:
            text = Pilot.get(home).open(url)
            return text.split("\n\n", 1)[-1]          # drop the title and URL lines the browser puts first
        import html as _html
        import re as _re
        import httpx
        page = httpx.get(url, timeout=20, follow_redirects=True).text
        page = _re.sub(r"(?is)<(script|style|noscript)[^>]*>.*?</\1>", " ", page)
        return _re.sub(r"\s+", " ", _html.unescape(_re.sub(r"<[^>]+>", " ", page))).strip()[:20000]

    return BrowserSearcher(rows, read)
STT_DEVICE = setting("ALPHA_STT_DEVICE", "", "Speech device: cuda | cpu | empty = auto-detect.")
STT_MODEL_OVERRIDE = setting("ALPHA_STT_MODEL", "",
                             "One-off speech model override that beats stt_settings.json; empty = none.")
SPEAK_ALOUD = setting("ALPHA_SPEAK_ALOUD", False, "Voice every reply through TTS.")
MIC_BOOT_DELAY_S = setting("ALPHA_MIC_BOOT_DELAY_S", 10.0,
                           "Seconds to let the mind boot before the microphone opens.")
WAKE_WORDS = setting("ALPHA_WAKE_WORDS", ("hey", "hi"),
                     "Words a spoken command must open with (comma-separated).")
CHAT_MAX_TOKENS = setting("ALPHA_CHAT_MAX_TOKENS", 256,
                          "Token budget for single-turn prompts (fallback replies, consolidation).")
CHAT_TEMPERATURE = setting("ALPHA_CHAT_TEMPERATURE", 0.2,
                           "Temperature for single-turn prompts (fallback replies, consolidation).")
NAMER_MAX_TOKENS = setting("ALPHA_CATEGORY_NAMER_MAX_TOKENS", 16,
                           "Token budget for naming a new concept category.")
REMINDER_INTERVAL_S = setting("ALPHA_REMINDER_INTERVAL_S", 10800,
                              "Seconds between reminders of stored notes (3 h).")
CONSOLIDATION_INTERVAL_S = setting("ALPHA_CONSOLIDATION_INTERVAL_S", 3600,
                                   "Seconds between sleep-like consolidation cycles (1 h).")
SPONTANEITY_MIN_S = setting("ALPHA_SPONTANEITY_MIN_S", 20.0,
                            "Shortest randomized pause between spontaneous-impulse checks.")
SPONTANEITY_MAX_S = setting("ALPHA_SPONTANEITY_MAX_S", 90.0,
                            "Longest randomized pause between spontaneous-impulse checks.")
DECAY_FLOOR = setting("ALPHA_CONSOLIDATION_DECAY_FLOOR", 0.05,
                      "Edge weight below which a decayed link is pruned during sleep.")
DEFAULT_RETENTION = setting("ALPHA_DEFAULT_MEMORY_RETENTION", 0.98,
                            "Per-sleep edge decay factor when no identity/temperament is loaded.")
CONSOLIDATE_EPISODES = setting("ALPHA_CONSOLIDATE_EPISODES", 40,
                               "Newest unconsolidated lived episodes per person a sleep looks at.")
CONSOLIDATE_CLUSTER_SIM = setting("ALPHA_CONSOLIDATE_CLUSTER_SIM", 0.55,
                                  "Similarity that puts two episodes in the same cluster for consolidation.")
CONSOLIDATE_MIN_EPISODES = setting("ALPHA_CONSOLIDATE_MIN_EPISODES", 2,
                                   "Episodes a cluster needs before its lasting fact is taken.")
CONSOLIDATE_MIN_RECALLS = setting("ALPHA_CONSOLIDATE_MIN_RECALLS", 3,
                                  "Or: times a cluster's episodes were recalled before its lasting fact is taken.")
CONSOLIDATE_FADE = setting("ALPHA_CONSOLIDATE_FADE", 0.5,
                           "Strength kept by an episode once its lasting fact is held (it fades faster).")
CONSOLIDATE_MAX_TOKENS = setting("ALPHA_CONSOLIDATE_MAX_TOKENS", 300, "Token budget for one consolidation.")
SLEEP_CHECK_S = setting("ALPHA_SLEEP_CHECK_S", 300.0, "Seconds between checks of whether Alpha needs to sleep.")
SLEEP_PRESSURE = setting("ALPHA_SLEEP_PRESSURE", 20.0,
                         "Sleep pressure (new experience since the last sleep) that makes Alpha sleep.")
SLEEP_IDLE_S = setting("ALPHA_SLEEP_IDLE_S", 600.0, "Quiet seconds needed before Alpha sleeps.")
SLEEP_MAX_S = setting("ALPHA_SLEEP_MAX_S", 21600.0,
                      "Longest Alpha stays awake once it has anything new to consolidate.")
SLEEP_READ_WEIGHT = setting("ALPHA_SLEEP_READ_WEIGHT", 0.2, "Sleep pressure added per passage read (a turn adds 1).")
NARRATIVE_MIN_SIM = setting("ALPHA_NARRATIVE_MIN_SIM", 0.5,
                            "Least a new self-story must match the current one to replace it at once.")
NARRATIVE_PERSIST = setting("ALPHA_NARRATIVE_PERSIST", 3,
                            "Sleeps in a row a far-off self-story must recur before identity moves to it.")
AUTOBIO_EPISODES = setting("ALPHA_AUTOBIOGRAPHY_EPISODES", 6,
                           "Recent episodes a sleep reflects on for its autobiography chapter.")
REPLAY_OLD_SHARE = setting("ALPHA_REPLAY_OLD_SHARE", 1.0,
                           "Older important episodes rehearsed in sleep per recent one (new with old).")
REPLAY_EPISODES = setting("ALPHA_SLEEP_REPLAY_EPISODES", 5,
                          "Recent episodes re-activated (replayed) during sleep.")
REPLAY_CUE_CHARS = setting("ALPHA_SLEEP_REPLAY_CUE_CHARS", 120,
                           "Characters of an episode used as its replay cue.")
READ_PER_SLEEP = setting("ALPHA_READ_PER_SLEEP", 8, "Passages Alpha reads in each sleep.")
PC_ASIDE_SAVE_EVERY = setting("ALPHA_PC_ASIDE_SAVE_EVERY", 10,
                             "Reading lessons between saves of the predictor.")
PC_LOG_EVERY = setting("ALPHA_PC_LOG_EVERY", 20, "Reading lessons between predictor telemetry events.")
PC_SLEEP_PAIRS = setting("ALPHA_PC_SLEEP_PAIRS", 300,
                         "Most pairs of real experience the predictor replays per sleep.")
PC_SLEEP_GAP_S = setting("ALPHA_PC_SLEEP_GAP_S", 1800.0,
                         "Two turns further apart than this are not one conversation (no sleep pair).")
READ_QUIET_S = setting("ALPHA_READ_QUIET_S", 60.0,
                      "Seconds without a message before Alpha starts reading on its own.")
READ_LOOP_PAUSE_S = setting("ALPHA_READ_LOOP_PAUSE_S", 2.0, "Pause between passages while reading.")
READ_RECHECK_S = setting("ALPHA_READ_RECHECK_S", 300.0,
                        "Seconds between checks for new books once the library is read.")
READ_PER_IDLE = setting("ALPHA_READ_PER_IDLE", 1, "Passages Alpha reads on a quiet idle moment.")
LOOKUP_SHARE_COOLDOWN_S = setting("ALPHA_LOOKUP_SHARE_COOLDOWN_S", 600,
                                  "Least seconds between Alpha mentioning things it looked up.")
GENERALIZE_EPISODES = setting("ALPHA_SLEEP_GENERALIZE_EPISODES", 8,
                              "Recent episodes distilled into durable facts during sleep.")
GENERALIZE_MIN_FACT_CHARS = setting("ALPHA_SLEEP_MIN_FACT_CHARS", 8,
                                    "Shortest distilled fact kept (characters).")
GENERALIZE_MAX_KEYWORDS = setting("ALPHA_SLEEP_FACT_KEYWORDS", 6,
                                  "Keywords a distilled fact is linked to.")
ACTION_NOVELTY = setting("ALPHA_ACTION_TURN_NOVELTY", 0.5,
                         "Novelty an action (non-conversation) turn feeds the drives.")
PC_SIZES = setting("ALPHA_PC_SIZES", [768, 1024, 384],
                   "Predictive organ layers: cue (2x embedding = turn + reply) -> hidden -> next turn. "
                   "One wide layer beat 256-128 on 383k borrowed transitions (+0.070 vs +0.046 skill).")

# One logging config. basicConfig is a no-op once handlers exist, so the previous
# six stacked calls only ever applied the first this is that one, made explicit.
logging.basicConfig(
    filename=log_path('Alpha.log'),
    format='%(asctime)s - %(levelname)s - %(message)s',
    level=logging.INFO,
)

def is_admin():
    import ctypes
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except:
        return False

# OpenVox is the single, fully-offline voice stack for both speaking (TTS) and
# listening (STT). No cloud, no API keys audio never leaves the machine.
# oPENvOX PROVIDES Speech synthisis and recognition, with GPU acceleration when available. It is a fully offline solution, and the voice is a built-in name or an .ovx profile path 
tts_engine = None
tts_lock = threading.Lock()  # Lock for thread-safe TTS
_tts_speed = None            # cached speaking-rate multiplier (from settings)

# Load TTS settings from tts_settings.json
TTS_CONFIG_FILE = config_path("tts_settings.json")

def load_tts_settings():
    import json
    try:
        with open(TTS_CONFIG_FILE, "r") as file:
            return json.load(file)
    except (FileNotFoundError, json.JSONDecodeError):
        logging.info("TTS settings file not found or invalid. Using default settings.")
        return {
            "voice": None,  # OpenVox built-in voice name (e.g. "af_heart") or an .ovx profile path
            "speed": None,  # optional speaking rate multiplier
        }

def initialize_tts():
    """Build the OpenVox TTS engine. It auto-selects the GPU when available and
    falls back to CPU. The voice is a built-in name or an .ovx profile path.
    Settings are read once here and cached, not re-read on every utterance."""
    global tts_engine, _tts_speed
    tts_settings = load_tts_settings()
    _tts_speed = tts_settings.get("speed") or (TTS_SPEED or None)
    voice = tts_settings.get("voice") or TTS_VOICE
    if tts_engine is None:
        tts_engine = TTSEngine(voice=voice)

def external_speak(audio):
    with tts_lock:  # Ensure thread-safe operation of TTS engine
        if tts_engine is None:
            logging.info("TTS engine not initialized yet; initializing now...")
            initialize_tts()

        if tts_engine:
            if _tts_speed:
                tts_engine.say(audio, speed=_tts_speed)
            else:
                tts_engine.say(audio)  # synthesize and speak, fully offline
        else:
            logging.error("Failed to initialize TTS engine.")

# Speech recognition setup OpenVox streaming STT (neural VAD, offline). Built
# lazily so startup stays fast and the model only loads once we listen. The model
# is configurable so you can switch it without editing code (see below); it
# defaults to distil-large-v3 (near large-v3 accuracy at a fraction of the cost,
# far more accurate than base, which mis-heard commands in earlier runs).
stt_engine = None

# STT settings live in stt_settings.json (mirrors tts_settings.json):
#   {"model": "distil-large-v3", "language": "en", "device": null}
# model    tiny | base | small | distil-large-v3 | large-v3
# device   "cuda" | "cpu" | null (null = auto-detect, CPU fallback)
# The ALPHA_STT_MODEL env var overrides "model" for quick one-off switches.
STT_CONFIG_FILE = config_path("stt_settings.json")

def load_stt_settings():
    import json
    defaults = {"model": STT_MODEL_DEFAULT, "language": STT_LANGUAGE, "device": STT_DEVICE or None}
    try:
        with open(STT_CONFIG_FILE, "r") as file:
            file_settings = json.load(file)
    except (FileNotFoundError, json.JSONDecodeError):
        logging.info("STT settings file not found or invalid. Using default settings.")
        file_settings = {}
    # File values override defaults (ignore nulls); env var wins over everything.
    merged = {**defaults, **{k: v for k, v in file_settings.items() if v is not None}}
    if STT_MODEL_OVERRIDE:
        merged["model"] = STT_MODEL_OVERRIDE
    return merged

def get_stt_engine():
    global stt_engine
    if stt_engine is None:
        cfg = load_stt_settings()
        kwargs = {"model": cfg["model"], "language": cfg["language"]}
        # Only pass device when set; otherwise let OpenVox auto-detect (GPU with
        # automatic CPU fallback).
        if cfg.get("device"):
            kwargs["device"] = cfg["device"]
        logging.info(f"Loading STT model '{cfg['model']}' (device={cfg.get('device') or 'auto'})")
        stt_engine = STTEngine(**kwargs)
    return stt_engine


_EVENT_SINK = None  # callable(name: str, value) -> None, or None


def set_event_sink(fn):
    """Register where Brain narrates its inner life (thought/feeling/state/heard/said/...).
    None restores the silent default. The web backend sets this."""
    global _EVENT_SINK
    _EVENT_SINK = fn


def _ui(name, value=""):
    """Narrate one event to the registered sink; a no-op when none is set (headless)."""
    sink = _EVENT_SINK
    if sink is not None:
        try:
            sink(name, value)
        except Exception:
            pass

# --- Local LLM: Alpha.gguf (Llama 3.2 1B Instruct) via llama-cpp-python ---
# Replaces the old OpenRouter cloud calls. Loaded lazily on first use so startup
# stays fast and the model only occupies RAM once something needs it.
# 
_LOCAL_LLM = None

def get_local_llm():
    global _LOCAL_LLM
    if _LOCAL_LLM is None:
        # local llama-cpp-python, or a llama-server on another machine (ALPHA_LLM_BACKEND)
        from Language_Drive.LLMRunner.remote import make_llm
        _LOCAL_LLM = make_llm()
    return _LOCAL_LLM

def local_llm_chat(prompt, max_tokens=CHAT_MAX_TOKENS, temperature=CHAT_TEMPERATURE, system=None):
    """Run a single-turn prompt through the local model. `system` carries the
    persona so replies speak in-character. Returns text, or None on failure
    (callers already handle a None/empty result)."""
    try:
        return get_local_llm().ask(prompt, system=system, max_tokens=max_tokens, temperature=temperature)
    except Exception as e:
        logging.error(f"Local LLM error: {e}")
        return None


class LazyLLM:
    """Defers model load until the mind first reasons. Handed to AlphaMind so the
    cognitive loop chooses actions and extracts memory with the real model —
    Alpha thinks its way to a decision instead of matching keywords without
    paying the 1.3GB load cost at startup."""
    def ask(self, *a, **k):
        return get_local_llm().ask(*a, **k)

    def chat(self, *a, **k):
        return get_local_llm().chat(*a, **k)

    def json(self, *a, **k):
        return get_local_llm().json(*a, **k)


def _name_category(child_names, llm):
    """One short category noun for a cluster of concepts, via the cortex. Fail-soft
    to '' (caller skips naming this cycle). No assistant framing in the prompt."""
    try:
        prompt = render("core/category_namer", concepts=", ".join(child_names[:8]))
        raw = llm.ask(prompt, system=msg("core/category_namer_system"),
                      max_tokens=NAMER_MAX_TOKENS, temperature=0.0) or ""
        word = raw.strip().strip(".").split()[0:1]
        return (word[0].lower() if word else "")
    except Exception:
        return ""

# Map Alpha's feeling to an iris hue so the eye's color *is* its mood.
_FEELING_COLORS = {
    "excited": (255, 90, 40), "happy": (255, 170, 40), "content": (120, 210, 150),
    "calm": (90, 190, 220), "curious": (150, 130, 255), "gloomy": (90, 110, 160),
    "sad": (70, 90, 150), "anxious": (230, 200, 70), "angry": (255, 50, 50),
}
_DEFAULT_IRIS = (255, 40, 40)  # Alpha's signature red

# Consolidation passes, in the order consolidate_once runs them; any can be
# skipped (the Proving Ground's -hierarchy ablation skips "hierarchy").
CONSOLIDATION_PASSES = ("decay", "autobiography", "replay", "generalize",
                        "prune", "read", "hierarchy", "pc_replay", "dream")
# Organs the Proving Ground can switch off through the workspace's None-seams.
ABLATABLE = frozenset({"appraiser", "predictor", "affect", "graph_recall", "reading", "lookup",
                       "volatility", "progress", "aversion", "anticipation", "retriever", "people",
                       "followups", "recall_gate", "censor"})



def _silence_recall(ws):
    """The -graph_recall ablation: every recall path the workspace can take
    returns nothing, while encoding carries on, so the scenario stays comparable
    and only the organ's contribution to the reply is removed."""
    ws._recall_concepts = lambda text: []
    ws._recall_semantic = lambda text: []
    ws._recall_episodes = lambda text: []
    if ws.controller is not None:
        ws.controller.retrieve_texts = lambda text, k=5: []


def grounded(fact: str, source: str) -> bool:
    """A lasting fact may only state particulars its episodes contain: every
    name-like word (capitalised past the first word) and every number in it
    must appear in them. The cortex restating "Brithplol" as "Brithpol" made a
    false memory that then outranked the true one."""
    import re as _re
    words = _re.findall(r"[A-Za-z][A-Za-z'-]*|\d+", fact or "")
    hay = (source or "").lower()
    for k, w in enumerate(words):
        if w.isdigit() or (k > 0 and w[0].isupper() and w.lower() not in ("i", "alpha", "user")):
            if w.lower().strip("'").removesuffix("'s") not in hay:
                return False
    return True


def borrowed(story: str, told: str, own: str = "") -> list[str]:
    """Names and places in Alpha's self-story that came from what people told
    it (their towns, their dogs): a source-monitoring error, someone else's
    life recalled as one's own. `own`: Alpha's own name and words."""
    import re as _re
    hay, mine = (told or "").lower(), (own or "").lower()
    out = []
    for m in _re.finditer(r"[A-Za-z][A-Za-z'-]{3,}", story or ""):
        w = m.group(0)
        if m.start() > 0 and w[0].isupper() and w.lower() in hay and w.lower() not in mine and w not in out:
            out.append(w)
    return out


def outdated(fact: str, um) -> bool:
    """A fact naming a value the person has since left behind ("lives in
    Naesfeirplo" after they moved on to Tokquamtroum). The night replays old
    episodes; what they said then must not overwrite what is true now."""
    if um is None or not hasattr(um, "past"):
        return False
    import re as _re
    now = " ".join(um.beliefs()).lower()
    left = set()
    for p in um.past():
        for m in _re.finditer(r"[A-Za-z][A-Za-z'-]{3,}|\d+", p.get("text", "")):
            w = m.group(0)
            if (w.isdigit() or (w[0].isupper() and m.start() > 0)) and w.lower() not in now:
                left.add(w.lower())
    return any(w.lower() in left for w in _re.findall(r"[A-Za-z][A-Za-z'-]{3,}|\d+", fact or ""))


class Brain:
    def __init__(self, background=True, ablate=frozenset()):
        """`background=False` starts no reminder/consolidation/spontaneity threads,
        so a sandboxed mind only acts when a script drives it. `ablate` switches
        organs off (see ABLATABLE) for the Proving Ground's ablation matrix.
        Defaults are live Alpha, unchanged."""
        super().__init__()
        self.background = bool(background)
        self.ablate = frozenset(ablate or ())
        unknown = self.ablate - ABLATABLE
        if unknown:
            raise ValueError(f"unknown organs to ablate: {sorted(unknown)}")
        telemetry.configure(state_path("telemetry.sqlite"))
        self._state_dir = state_dir()
        if self.background:
            statelock.write_lock(self._state_dir)   # a live mind owns this state
        # Initialize SQLite connections
        import sqlite3
        import queue
        self.memory_conn = sqlite3.connect(state_path('memory.sqlite'))

        self.ready_queue = queue.PriorityQueue()
        self.mutex = threading.Lock()
        self.suspended = False
        self.lock = threading.Lock()  # Ensure thread safety
        # Serializes the cognitive loop: the voice thread and the GUI thread both
        # call think(), and GraphMemory's in-memory graph isn't thread-safe.
        # Reentrant so think_and_reply can hold it across its think() call.
        self.mind_lock = threading.RLock()
        # When a GUI turn is in flight this is a list that captures what Alpha
        # would say, so the window can display it (voice turns leave it None).
        self._reply_buffer = None
        self.listening = True
        self.processing = False
        self.speak_aloud = SPEAK_ALOUD
        self.processed_commands = set()

        self.memories = []
        self.reminder_interval = REMINDER_INTERVAL_S
        # Memory is no longer wiped. This is how often the graph is gently decayed
        # (consolidated), not deleted.
        self.consolidation_interval = CONSOLIDATION_INTERVAL_S

        # Create cursors
        self.memory_cursor = self.memory_conn.cursor()

        self.log_file = open(log_path("Alpha.log"), "a")
        if self.background:
            self.start_background_tasks()

        # Create tables if they don't exist
        self.setup_tables()

        # In-memory list to track stored memories
        self.memories = self.load_memories()

        # The wired brain: GraphMemory (persistent, no wipe) + cognitive loop +
        # world model / planner. Every command now runs as a full cognitive cycle
        # through self.mind. Built defensively so a missing package can never stop
        # the assistant from booting.
        self.mind = None
        self._load_identity()   # who Alpha is (persona + temperament)
        self._init_mind()       # ...applied into the cognitive loop here
        # Phase 2 Self & Other: metacognition, a model of the user, a life story.
        
        from Self_Drive.SelfModel.self_model import SelfModel
        from Self_Drive.SelfModel.user_model import UserModel
        from Self_Drive.SelfModel.autobiography import Autobiography
        self.self_model = SelfModel()
        self.user_model = UserModel.load(state_path("alpha_user_model.json"))
        self._init_people()
        self.autobiography = Autobiography.load(state_path("alpha_autobiography.json"))
        
        # Phase 3 Motivation & Imagination: drives, imagination, gated agency.
        from Motivation_Drive.Drives.drives import DriveSystem
        from Executive_Drive.Agency.intent import IntentGate, InhibitionControl
        from Executive_Drive.Imagination.imagination import Simulator
        self.drives = DriveSystem.load(state_path("alpha_drives.json"))
        self.intent_gate = IntentGate()
        self.inhibition = InhibitionControl()
        self.simulator = Simulator()
        
        # Phase 4 Deep Memory: forgetting, reconsolidation, habits.
        from Memory_Drive.Episodic.forgetting import ForgettingCurve
        from Memory_Drive.Episodic.reconsolidation import Reconsolidator
        from Memory_Drive.Procedural.procedural import ProceduralMemory
        from Motivation_Drive.Reward.reward import RewardSignal, text_valence
        self.forgetting = ForgettingCurve()
        self.reconsolidator = Reconsolidator(self.mind.memory) if self.mind is not None else None
        self.procedural = ProceduralMemory(self.mind.memory) if self.mind is not None else None
        self._reward = RewardSignal()
        
        # Phase 5 Spontaneous Mind: dreaming and emotion regulation.
        from Executive_Drive.Imagination.wandering import Wanderer
        from Emotion_Drive.Regulation.regulation import EmotionRegulator
        self.wanderer = Wanderer(self.mind.memory) if self.mind is not None else None
        self.regulator = EmotionRegulator()
        
        self._init_workspace()  # conversational cognitive core (Global Workspace)
        self._init_reading()    # Phase 8a: reads its library on its own
        self._init_inquiry()    # Phase 8b: looks things up by itself
        self.reading_session = False   # the console's Read button: read until the library is done
        self._last_user_at = 0.0
        if self.background:
            threading.Thread(target=self._spontaneity_loop, daemon=True).start()
            threading.Thread(target=self._reading_loop, daemon=True).start()
        import atexit
        atexit.register(self._shutdown_memory)  # durable memory flush on exit

    async def short(self):
        try:
            await asyncio.gather(
                self.run_assistant()
            )
        except Exception as e:
            logging.error(f"An error occurred: {e}")

    def resolve_path(self, relative_path):
        
        base_dir = os.path.dirname(os.path.abspath(__file__))
        return os.path.join(base_dir, relative_path)
        
    def say(self, text):
        """Everything Alpha says goes through here. On a browser turn it captures the
        reply for think_and_reply's return value and narrates the authoritative final
        line as 'reply_done' (closing the token-streamed line). Off-turn a background
        musing it narrates the whole line as 'said'."""
        if not text:
            return
        gui_turn = self._reply_buffer is not None
        if gui_turn:
            self._reply_buffer.append(str(text))
            _ui("reply_done", str(text))
        else:
            _ui("said", str(text))
        _ui("state", "speaking")
        if self.speak_aloud:
            external_speak(text)
        _ui("state", "listening")

    def respond(self, text):
        """Alpha's default action: answer as *itself*, reasoning over what it
        recalls. The reply is grounded in memory (the recalled concepts) and
        voiced through this individual's persona so it has a point of view, not
        a generic assistant tone."""
        context = ""
        if self.mind is not None:
            try:
                context = self.mind.recall_context(text)
            except Exception as e:
                logging.error(f"recall for respond failed: {e}")
        name = self.identity.name if self.identity is not None else "Alpha"
        persona = self.identity.system_prompt() if self.identity is not None else None
        # Let the current feeling color the tone (it shifted with the last
        # cycle's prediction error). Don't name it let it show.
        if persona and self.mind is not None and getattr(self.mind, "affect", None) is not None:
            persona += "\n\n" + render("workspace/mood", feeling=self.mind.affect.emotion())
        prompt = f"{context}\n\nUser: {text}\n{name}:" if context else text
        reply = local_llm_chat(prompt, system=persona)
        if reply:
            self.say(reply)
        return "assisted"

    def setup_tables(self):
        """Create tables if they don't exist."""
        # memory table
        self.memory_cursor.execute('''
            CREATE TABLE IF NOT EXISTS memory (
                timestamp INTEGER PRIMARY KEY,
                memory_data TEXT
            )
        ''')

        self.memory_conn.commit()

    def load_memories(self):
        """Load memories from the short-term memory database into the in-memory list."""
        self.memory_cursor.execute('SELECT memory_data FROM memory')
        memories = self.memory_cursor.fetchall()
        return [memory[0] for memory in memories]

    def _load_identity(self):
        """Be who Alpha is. Load the persisted self, or be born now (a unique
        personality, values and temperament from a random genome) and remember it.
        This individual's temperament will tune the cognitive loop; its persona
        will color how it speaks."""
        self.identity = None
        try:
            from Self_Drive.Identity import Identity
            # The Proving Ground pins the genome so every config meets the same person.
            seed = os.environ.get("ALPHA_IDENTITY_SEED")
            self.identity = Identity.load_or_create(state_path("alpha_identity.json"),
                                                    seed=int(seed) if seed else None,
                                                    llm=LazyLLM())
            logging.info(f"I am {self.identity.name}. {self.identity.tagline}")
        except Exception as e:
            logging.warning(f"Identity unavailable, running without a persona: {e}")

    def _init_mind(self):
        """Assemble the brain. GraphMemory is Alpha's memory; the cognitive loop,
        reasoning with the local model over what it recalls, drives everything.
        There is no hardcoded command table Alpha decides what to do by
        thinking. Its temperament (from its identity) tunes value learning,
        planning depth and memory retention. Fails soft."""
        try:
            from Core.mind import AlphaMind
        except Exception as e:
            logging.warning(f"AlphaMind unavailable: {e}")
            self.mind = None
            return
        try:
            # The local model is the reasoner (loaded lazily on first thought).
            self.mind = AlphaMind(memory_path=state_path("alpha_graph_memory.sqlite"), llm=LazyLLM())
            self._register_capabilities(self.mind)
            self.mind.build()
            
            # Make the personality causal: push its temperament into the value
            # system, planner and memory so this Alpha thinks like itself.
            if self.identity is not None:
                try:
                    from Self_Drive.Identity import apply_to_mind
                    apply_to_mind(self.identity, self.mind)
                except Exception as e:
                    logging.error(f"Failed to apply identity to mind: {e}")
            logging.info(f"AlphaMind online: {self.mind.stats()}")
        except Exception as e:
            logging.error(f"Failed to build AlphaMind: {e}")
            self.mind = None

    def _init_reading(self):
        """Phase 8a: Alpha reads its library on its own and keeps what it learns."""
        self.reading = None
        if "reading" in getattr(self, "ablate", frozenset()) or self.mind is None:
            return
        try:
            from Memory_Drive.Reading import Grounder, LibrarySource, ReadingLedger, ReadingOrgan
            self.reading = ReadingOrgan(LibrarySource(library_dir()),
                                        ReadingLedger(state_path("reading.sqlite")),
                                        Grounder(LazyLLM(), self.mind.memory),
                                        cache_dir=state_path("reading_cache"),
                                        on_passage=self._read_teaches)
        except Exception as e:
            logging.error(f"Reading unavailable: {e}")

    def _predictor(self):
        ws = getattr(self, "workspace", None)
        pc = getattr(ws, "predictor", None) if ws is not None else None
        return pc if pc is not None and hasattr(pc, "learn_aside") else None

    def _embed(self, text):
        try:
            v = self.mind.memory.embedder.embed(text)
            import numpy as _np
            v = _np.asarray(v, dtype=_np.float32).ravel()
            return v if v.size and _np.all(_np.isfinite(v)) else None
        except Exception as e:
            logging.error(f"Embed failed: {e}")
            return None

    def _read_teaches(self, item, idx, passages, n_facts=0):
        """Phase 12-A: every passage read is also a lesson for the predictor:
        from this passage, predict the next (in its own lane, aside from the
        conversation). Phase 12-B: and a `read` event for the console."""
        self.note_experience(SLEEP_READ_WEIGHT)
        pc = self._predictor()
        surprise = None
        if pc is not None and idx + 1 < len(passages):
            a, b = self._embed(passages[idx]), self._embed(passages[idx + 1])
            if a is not None and b is not None:
                surprise = pc.learn_aside(a, b, source="reading")
        telemetry.record("read", book=item.title, passage=idx + 1, of=len(passages),
                         facts=n_facts, surprise=surprise)
        if surprise is None:
            return
        n = pc.lessons.get("reading", 0)
        if n % max(1, int(PC_ASIDE_SAVE_EVERY)) == 0:
            pc.save()
        if n % max(1, int(PC_LOG_EVERY)) == 0:
            self._log_predictor("reading")

    def _log_predictor(self, why: str, replay: dict | None = None) -> None:
        """Phase 12-A: what the predictor has learned, for the console."""
        pc = self._predictor()
        if pc is None:
            return
        try:
            sk = pc.heldout_skill() or {}
            telemetry.record("pc", why=why, **{f"lessons_{k}": v for k, v in pc.lessons.items()},
                             surprise_talk=(pc.last_stats or {}).get("err_pc"),
                             surprise_reading=pc.last_aside_surprise,
                             skill_copy=sk.get("skill_copy"), skill_mean=sk.get("skill_mean"),
                             **({f"replay_{k}": v for k, v in replay.items()
                                 if isinstance(v, (int, float, bool)) or v is None} if replay else {}))
        except Exception as e:
            logging.error(f"Predictor telemetry failed: {e}")

    def _sleep_sequences(self) -> list:
        """Phase 12-A: real experience for the predictor to replay in sleep, as
        the hippocampus replays the day's sequences: consecutive turns of a
        conversation (from telemetry) and consecutive passages of books read."""
        pairs: list[tuple[str, str]] = []
        try:
            turns = [e for e in telemetry.read("turn") if e.get("user")]
            for a, b in zip(turns, turns[1:]):
                if b["ts"] - a["ts"] <= PC_SLEEP_GAP_S:
                    pairs.append((a["user"], b["user"]))
        except Exception as e:
            logging.error(f"Sleep turns failed: {e}")
        try:
            organ = getattr(self, "reading", None)
            if organ is not None:
                read_upto = {r["id"]: int(r.get("next_passage") or 0) for r in organ.ledger.rows()}
                for item in organ.source.items():
                    upto = read_upto.get(item.id, 0)
                    if upto >= 2:
                        ps = organ.passages(item)
                        pairs += [(ps[j], ps[j + 1]) for j in range(min(upto, len(ps)) - 1)]
        except Exception as e:
            logging.error(f"Sleep passages failed: {e}")
        pc = self._predictor()
        rng = random.Random((pc.n_seen if pc is not None else 0) + len(pairs))
        if len(pairs) > PC_SLEEP_PAIRS:
            pairs = rng.sample(pairs, int(PC_SLEEP_PAIRS))
        out = []
        for a, b in pairs:
            va, vb = self._embed(a), self._embed(b)
            if va is not None and vb is not None:
                out.append((va, vb))
        return out

    def _reading_loop(self):
        """Read on its own: passage after passage whenever nobody has spoken for a
        while (or while a reading session from the console is on), pausing while
        a conversation turn is in flight."""
        import time as _t
        while True:
            _t.sleep(READ_LOOP_PAUSE_S)
            try:
                if getattr(self, "reading", None) is None or self.suspended or self.processing:
                    continue
                quiet = clock.now() - getattr(self, "_last_user_at", 0.0) >= READ_QUIET_S
                if not (quiet or self.reading_session):
                    continue
                self.reading.prepare()            # open books outside the lock (can take minutes)
                with self.mind_lock:
                    r = self.reading.read(1)
                if r.get("items_done"):
                    _ui("thought", "finished reading " + ", ".join(r["items_done"]))
                if not r.get("passages") and not r.get("failed"):
                    if self.reading_session:
                        self.reading_session = False
                        _ui("thought", "I have read everything in my library")
                    _t.sleep(READ_RECHECK_S)      # nothing left: look for new books now and then
            except Exception as e:
                logging.error(f"Reading loop error: {e}")

    def _read_idle(self):
        """A quiet moment: read a little. Returns the organ's stats, or None."""
        if getattr(self, "reading", None) is None or READ_PER_IDLE <= 0:
            return None
        with self.mind_lock:
            r = self.reading.read(READ_PER_IDLE)
        if r.get("items_done"):
            _ui("thought", "finished reading " + ", ".join(r["items_done"]))
        return r

    def _init_inquiry(self):
        """Phase 8b: questions Alpha wonders about, looked up on the web in idle
        moments, only while the user has web learning switched on."""
        self.lookup_policy = self.inquiry_queue = self.inquirer = None
        self._last_share = 0.0
        if "lookup" in getattr(self, "ablate", frozenset()) or self.mind is None:
            return
        try:
            from Executive_Drive.Inquiry import EgressPolicy, Inquirer, InquiryQueue
            from Memory_Drive.Reading import Grounder
            from Memory_Drive.Reading.web import FixtureSearcher, WikipediaSearcher
            policy = EgressPolicy(state_path("web_learning.json"))
            queue = InquiryQueue(state_path("inquiries.sqlite"), enabled=policy.is_enabled)
            fixture = os.environ.get("ALPHA_LOOKUP_FIXTURE")   # tests and sandboxes: never the network
            searcher = (FixtureSearcher(fixture) if fixture
                        else _browser_searcher() if str(LOOKUP_SOURCE).lower() == "browser" else None) or (
                WikipediaSearcher(policy.fetch_json))
            self.inquirer = Inquirer(LazyLLM(), searcher, Grounder(LazyLLM(), self.mind.memory),
                                     policy, queue)
            self.lookup_policy, self.inquiry_queue = policy, queue
            if getattr(self, "workspace", None) is not None:
                self.workspace.inquiry = queue
        except Exception as e:
            logging.error(f"Web learning unavailable: {e}")

    def idle_once(self, now=None):
        """One quiet moment: look up one due question, else read a little."""
        r = self._inquire(now)
        if r is not None:
            return {"lookup": r}
        if getattr(self, "background", False):
            return {}                 # a live mind reads in its own loop (_reading_loop)
        read = self._read_idle()
        return {"read": read} if read is not None else {}

    def _inquire(self, now=None):
        policy = getattr(self, "lookup_policy", None)
        queue = getattr(self, "inquiry_queue", None)
        if policy is None or queue is None or not policy.enabled:
            return None
        import time as _time
        now = clock.now() if now is None else now
        inq = queue.next_due(now)
        if inq is None:
            return None
        from Executive_Drive.Inquiry import private_terms
        terms = set()
        for um in self._all_user_models():             # every person's name and facts stay private
            terms |= set(private_terms(um, now))
        if getattr(self, "people", None) is not None:
            terms |= {p.name.lower() for p in self.people.people.values() if p.name}
        with self.mind_lock:
            r = self.inquirer.resolve(inq, terms, now=now,
                                      on_query=lambda q: _ui("thought", f"looking up: {q}"))
        r = dict(r, subject=inq.subject, origin=inq.origin)
        telemetry.record("lookup", question=inq.question, origin=inq.origin, subject=inq.subject,
                         status=r.get("status"), query=r.get("query"), title=r.get("title"),
                         url=r.get("url", ""), facts=list(r.get("facts") or []))
        note = {"learned": f"learned from Wikipedia: {r.get('title')} ({len(r.get('facts') or [])} facts)",
                "private": "skipped a search: it mentioned something personal",
                "no_results": f"found nothing useful for: {r.get('query')}",
                "error": "a lookup failed; I will try again later"}.get(r.get("status"))
        if note:
            _ui("thought", note)
        if r.get("status") == "learned":
            self._share_lookup(inq, r, now)
        return r

    def _share_lookup(self, inq, r, now):
        """Mention what was just learned in one line, if someone is around and
        Alpha has not done so recently."""
        if not (getattr(self, "background", False) and getattr(self, "workspace", None) is not None
                and not getattr(self, "suspended", False) and not getattr(self, "processing", False)):
            return
        if now - getattr(self, "_last_share", 0.0) < LOOKUP_SHARE_COOLDOWN_S:
            return
        self._last_share = now
        seed = render("core/share_lookup", question=inq.question, title=r.get("title"),
                      facts=" ".join((r.get("facts") or [])[:3]))
        with self.mind_lock:
            line = self.workspace.self_initiate(seed)
        if line:
            self.say(line)

    def _init_people(self):
        """Phase 15-C: the people Alpha knows. The one "user" of earlier phases
        becomes the first person (their model, fears and memories move with them)."""
        self.people, self._person_cache = None, {}
        if "people" in getattr(self, "ablate", frozenset()):
            return
        try:
            from Self_Drive.SelfModel.people import People
            ppl = People.load(state_path("people.json"))
            ppl.migrate(state_dir(), state_path("alpha_user_model.json"), state_path("alpha_aversion.json"),
                        memory=self.mind.memory if self.mind is not None else None)
            self.people = ppl
            self.user_model = self._person_organs(ppl.current)[0]
        except Exception as e:
            logging.error(f"People unavailable, one user only: {e}")
            self.people = None

    def _person_organs(self, pid):
        """(user model, fear marks) of one person, loaded once."""
        if pid not in self._person_cache:
            from Self_Drive.SelfModel.user_model import UserModel
            um = UserModel.load(self.people.file_for(pid, "user_model.json"))
            av = None
            if "aversion" not in getattr(self, "ablate", frozenset()):
                from Emotion_Drive.Affect.aversion import AversionMemory
                av = AversionMemory.load(self.people.file_for(pid, "aversion.json"))
            self._person_cache[pid] = (um, av)
        return self._person_cache[pid]

    def _followups_for(self, pid):
        """One person's follow-ups (Phase 15-E), loaded once."""
        cache = self.__dict__.setdefault("_followup_cache", {})
        if pid not in cache:
            from Executive_Drive.Goals.followups import FollowUps
            ppl = getattr(self, "people", None)
            path = (ppl.file_for(pid, "followups.json") if ppl is not None and pid in ppl.people
                    else state_path("alpha_followups.json"))
            cache[pid] = FollowUps.load(path)
        return cache[pid]

    def _all_user_models(self):
        if getattr(self, "people", None) is None:
            return [getattr(self, "user_model", None)]
        return [self._person_organs(pid)[0] for pid in self.people.people]

    def _organ(self, name: str):
        """Phase 11's small organs, each loaded from state unless ablated."""
        if name in getattr(self, "ablate", frozenset()):
            return None
        try:
            if name == "volatility":
                from Emotion_Drive.Arousal.volatility import VolatilityMonitor
                return VolatilityMonitor.load(state_path("alpha_volatility.json"))
            if name == "progress":
                from Motivation_Drive.Drives.progress import LearningProgress
                return LearningProgress.load(state_path("alpha_progress.json"))
            if name == "aversion":
                from Emotion_Drive.Affect.aversion import AversionMemory
                return AversionMemory.load(state_path("alpha_aversion.json"))
            if name == "retriever":
                from Memory_Drive.Plasticity.retriever import RetrievalHead
                dim = int(getattr(self.mind.memory.embedder, "dim", 0) or 384)
                return RetrievalHead(state_path("alpha_retriever.pt"), dim=dim)
        except Exception as e:
            logging.error(f"Failed to build {name}: {e}")
        return None

    def _init_workspace(self):
        """Build the Global Workspace Alpha's conversational cognitive core. It
        reuses the mind's durable memory and affect, this individual's identity,
        and the shared local model, and narrates its inner monologue to the UI."""
        self.workspace = None
        if self.mind is None:
            logging.warning("No mind; workspace unavailable (degraded to respond()).")
            return
        ablate = getattr(self, "ablate", frozenset())
        try:
            from Executive_Drive.Workspace.workspace import GlobalWorkspace
            from Memory_Drive.Episodic.episodic import EpisodicMemory
            from Memory_Drive.Engine.memory_engine import MemoryController
            from Memory_Drive.Procedural.procedural import ProceduralMemory
            from Memory_Drive.Plasticity.plasticity import FastWeightMemory
            episodic = EpisodicMemory(self.mind.memory, reconsolidator=self.reconsolidator)
            affect = None if "affect" in ablate else self.mind.affect
            controller = MemoryController(
                memory=self.mind.memory,
                episodic=episodic,
                forgetting=self.forgetting,
                affect=affect,
            )
            reasoning_policy = ProceduralMemory(self.mind.memory, relation="reasoning")
            try:
                from Memory_Drive.Plasticity.predictive_coding import CORPUS, PredictiveCodingMemory
                from Core.paths import ROOT
                corpus = CORPUS if os.path.isabs(CORPUS) else os.path.join(ROOT, CORPUS)
                # reply-aware cue (this turn + Alpha's reply -> next turn); pretrains
                # on borrowed dialogue while asleep when a corpus has been prepared
                predictor = PredictiveCodingMemory(path=state_path("alpha_pc_net.pt"),
                                                   sizes=list(PC_SIZES),
                                                   corpus_path=corpus if os.path.exists(corpus) else None)
            except Exception as e:
                logging.error("PredictiveCoding unavailable (%s); using FastWeightMemory", e)
                try:
                    predictor = FastWeightMemory(path=state_path("alpha_fastweights.npz"))
                except Exception as e2:
                    logging.error("Failed to build predictor: %s", e2)
                    predictor = None
            if "predictor" in ablate:
                predictor = None
            appraiser = None
            thresholds = None
            if "appraiser" not in ablate:
                try:
                    from Executive_Drive.Workspace.appraisal import Appraiser
                    appraiser = Appraiser(LazyLLM(), self.mind.memory.embedder)
                except Exception as e:
                    logging.error("appraiser init failed, running heuristic gates: %s", e)
                try:
                    from Memory_Drive.Engine.adaptive import ThresholdStore
                    thresholds = ThresholdStore(state_path("alpha_thresholds.json"))
                except Exception as e:
                    logging.error("threshold store init failed: %s", e)
            from Emotion_Drive.Arousal.expectation import Expectations
            self.workspace = GlobalWorkspace(
                llm=LazyLLM(),
                memory=self.mind.memory,
                affect=affect,
                identity=self.identity,
                narrate=lambda kind, text: _ui(kind, text),
                self_model=self.self_model,
                user_model=self.user_model,
                drives=self.drives,
                simulator=self.simulator,
                episodic=episodic,
                controller=controller,
                reasoning_policy=reasoning_policy,
                predictor=predictor,
                appraiser=appraiser,
                thresholds=thresholds,
                volatility=self._organ("volatility"),
                progress=self._organ("progress"),
                aversion=(self._person_organs(self.people.current)[1] if getattr(self, "people", None)
                          else self._organ("aversion")),
                anticipate="anticipation" not in ablate,
                expectations=Expectations.load(state_path("alpha_expectations.json")),
                retriever=self._organ("retriever"),
                people=getattr(self, "people", None),
                person_organs=self._person_organs if getattr(self, "people", None) else None,
                followups_for=None if "followups" in ablate else self._followups_for,
                recall_gate="recall_gate" not in ablate,
                censor="censor" not in ablate,
            )
            if "graph_recall" in ablate:
                _silence_recall(self.workspace)
            logging.info("GlobalWorkspace online (MemoryController Gen 1).")
        except Exception as e:
            logging.error(f"Failed to build GlobalWorkspace: {e}")
            self.workspace = None

    def _shutdown_memory(self):
        """Flush and close durable memory on exit so nothing is lost and the DB
        file is complete. Registered with atexit; safe to call more than once."""
        if getattr(self, "background", False):
            statelock.clear_lock(getattr(self, "_state_dir", state_dir()))
        try:
            if self.mind is not None and getattr(self.mind, "memory", None) is not None:
                self.mind.memory.checkpoint()
                self.mind.memory.close()
        except Exception as e:
            logging.error(f"Memory shutdown error: {e}")
        try:
            if getattr(self, "user_model", None) is not None:
                self.user_model.save()
            for um, av in getattr(self, "_person_cache", {}).values():
                um.save()
                if av is not None:
                    av.save()
            if getattr(self, "people", None) is not None:
                self.people.save()
            if getattr(self, "autobiography", None) is not None:
                self.autobiography.save()
        except Exception as e:
            logging.error(f"Phase 2 state flush error: {e}")
        try:
            if getattr(self, "drives", None) is not None:
                self.drives.save()
        except Exception as e:
            logging.error(f"Drives flush error: {e}")
        try:
            pc = getattr(getattr(self, "workspace", None), "predictor", None)
            if pc is not None and hasattr(pc, "save_replay"):
                pc.save(replay=True)
        except Exception as e:
            logging.error(f"Predictor flush error: {e}")

    def _register_capabilities(self, mind):
        """Expose what Alpha can *do* to the cognitive loop no keywords, no
        patterns, no command table. The model reasons over the situation and what
        memory recalls, then picks one of these actions. Selection is thinking,
        not string-matching. Handlers return a short outcome label; 'assisted' is
        the goal state that rewards the value system."""
        mind.register("remember_this", self._wrap(
            lambda c: self.remember_this(c.split('remember', 1)[-1].strip())),
            patterns=[r"^\s*remember\s+(?:that\s+)?.+$"])
        # No "recall" action: recall is a conversational reflex, not a chosen
        # action. "What do you remember about X" is a question the intent gate
        # keeps it in the conversation path, where the workspace's relevance-gated,
        # gist-based recall composes one grounded reply. Registering it as an
        # action here would also let the planner/LLM select a raw-dump handler that
        # bypasses that gate, so it is deliberately absent.
        mind.register("clear_memory", self._wrap(self.clear_memories))
        mind.register("suspend", self._wrap(self.suspend_assistant),
            patterns=[r"^\s*(?:suspend|go\s+to\s+sleep|stand\s+by)\s*$"])
        mind.register("exit", self._wrap(self.exit))

        from Executive_Drive.Agency.actions import open_app, web_search, schedule_reminder
        import re as _re
        mind.register("open_app",
                      self._wrap(lambda c: open_app(_re.sub(r"(?i)^\s*(?:open|launch|start)\s+", "", c).strip())),
                      patterns=[r"^\s*(?:open|launch|start)\s+[\w .-]+$"])
        mind.register("web_search",
                      self._wrap(lambda c: web_search(_re.sub(r"(?i)^\s*(?:search(?:\s+for)?|google|look\s+up)\s+", "", c).strip())),
                      patterns=[r"^\s*(?:search|google|look\s+up)\b"])
        mind.register("set_reminder",
                      self._wrap(lambda c: schedule_reminder(
                          _re.sub(r"(?i)^\s*remind\s+me\s+to\s+", "", c).split(" in ")[0].split(" at ")[0].strip(),
                          c, speak=self.say)),
                      patterns=[r"^\s*(?:remind\s+me\s+to|set\s+a\s+reminder\s+to|set\s+an?\s+alarm)\b"])

        # Default action: answer by reasoning over recalled memory with the local
        # model. This not a keyword lookup is how Alpha handles open input.
        mind.register("respond", self._wrap(self.respond))
        mind.FALLBACK_ACTION = "respond"

    def _wrap(self, fn):
        """Adapt a Brain handler (0- or 1-arg) into the mind's Handler contract:
        (command) -> outcome label. Runs the real capability and reads what it
        returned: a failure label ('open_app_error', 'reminder_time_unclear',
        False) is passed on as a failure, anything else is 'assisted' so the
        value system is rewarded only for a capability that did its job."""
        import inspect
        from Core.mind import is_failure
        def handler(command):
            try:
                try:
                    n = len(inspect.signature(fn).parameters)
                except (ValueError, TypeError):
                    n = 1
                out = fn(command) if n >= 1 else fn()
            except Exception as e:
                logging.error(f"capability failed: {e}")
                return "failed"
            if out is False or (isinstance(out, str) and out.strip() and is_failure(out)):
                return out if isinstance(out, str) else "failed"
            return "assisted"
        return handler

    def start_background_tasks(self):
        """Start background threads for reminders and memory consolidation."""
        threading.Thread(target=self.reminder_loop, daemon=True).start()
        threading.Thread(target=self.consolidation_loop, daemon=True).start()

    def reminder_loop(self):
        import time
        """Periodically remind users of their stored memories."""
        while True:
            time.sleep(self.reminder_interval)
            if not self.suspended:
                self.remind_users()

    def _spontaneity_loop(self):
        """Alpha's inner life between turns: periodically let drives rise, and when an
        impulse crosses threshold (past its randomized cooldown), speak a self-initiated
        line. The check interval itself is randomized so there is no fixed, robotic
        cadence Alpha's spontaneity has a human, unpredictable rhythm."""
        import time
        import random
        last = time.time()
        while True:
            time.sleep(random.uniform(SPONTANEITY_MIN_S, SPONTANEITY_MAX_S))  # never a metronome
            try:
                now = time.time()
                self.drives.tick(now - last)
                last = now
                if self.suspended or self.processing:
                    continue
                imp = self.drives.impulse()  # boredom / social (curiosity is same-turn)
                if imp is not None and self.workspace is not None:
                    with self.mind_lock:
                        line = self.workspace.self_initiate(imp.seed)
                    if line:
                        self.say(line)
                else:
                    self.idle_once()
            except Exception as e:
                logging.error(f"Spontaneity loop error: {e}")

    def consolidation_loop(self):
        """Sleep-like memory consolidation, driven by sleep pressure (Borbely's
        process S): pressure builds with new experience (each turn, each passage
        read) and Alpha sleeps once it is high and things are quiet, or once it
        has been awake too long with anything new. No experience, no sleep."""
        import time
        self._last_sleep = clock.now()
        while True:
            time.sleep(SLEEP_CHECK_S)
            if self.sleep_due():
                self.consolidate_once()

    @staticmethod
    def _clusters(episodes, sim: float) -> list[list]:
        """Greedy clusters of episodes by meaning (cosine to the cluster's first)."""
        import numpy as np
        out: list[list] = []
        for e in episodes:
            v = None if e.embedding is None else np.asarray(e.embedding, dtype=np.float32)
            n = float(np.linalg.norm(v)) if v is not None else 0.0
            for c in out:
                head = c[0][1]
                if v is not None and head is not None and n and float(np.dot(v, head)) / n >= sim:
                    c.append((e, None))
                    break
            else:
                out.append([(e, None if v is None or not n else v / n)])
        return [[e for e, _ in c] for c in out]

    def consolidate_people(self) -> int:
        """Per person: ready clusters of their unconsolidated lived episodes become
        lasting facts in their model (the cortex states them, given what is already
        held, and says which held fact a new one replaces). Returns facts learned."""
        storage = self.mind.memory.storage
        people = getattr(self, "people", None)
        pids = list(people.people) if people is not None else [""]
        pids += [p for p in storage.persons_with_lived() if p and p not in pids]
        learned = 0
        llm = LazyLLM()
        for pid in pids:
            if people is not None and pid in people.people:
                um = self._person_organs(pid)[0]
            elif people is None:
                um = getattr(self, "user_model", None)
            else:
                continue
            eps = storage.unconsolidated_lived(pid, CONSOLIDATE_EPISODES)
            ready = [c for c in self._clusters(eps, CONSOLIDATE_CLUSTER_SIM)
                     if len(c) >= CONSOLIDATE_MIN_EPISODES or sum(e.recall_count for e in c) >= CONSOLIDATE_MIN_RECALLS]
            for cluster in ready:
                held = "\n".join(f"- {b}" for b in (um.beliefs() if um is not None else [])) or "- (nothing yet)"
                moments = "\n".join(f"- {e.content}" for e in sorted(cluster, key=lambda e: e.created))
                try:
                    out = llm.json(render("core/consolidate", held=held, moments=moments),
                                   max_tokens=CONSOLIDATE_MAX_TOKENS, temperature=0.0)
                except Exception as e:
                    logging.error(f"Consolidation call failed: {e}")
                    continue
                for f in (out.get("facts") if isinstance(out, dict) else None) or []:
                    fact = (f.get("fact") if isinstance(f, dict) else None) or ""
                    if len(fact.strip()) <= GENERALIZE_MIN_FACT_CHARS:
                        continue
                    if not grounded(fact, moments):
                        logging.info(f"Consolidation: dropped an ungrounded fact: {fact!r}")
                        continue
                    if outdated(fact, um):
                        logging.info(f"Consolidation: dropped an outdated fact: {fact!r}")
                        continue
                    replaces = f.get("replaces") if isinstance(f.get("replaces"), str) else None
                    if um is not None:
                        from Self_Drive.SelfModel.user_model import says_changed
                        changed = any(says_changed(e.content) for e in cluster)   # only on their own word
                        if replaces and replaces.strip() and changed:
                            old = um.replace(replaces, fact) or replaces
                            words = storage.distinctive(pid, old, fact)
                            if words:
                                storage.mark_stale(pid, words, storage.distinctive(pid, fact, old))
                        else:
                            um.add_lasting(fact, support=[e.id for e in cluster])
                    kws = [w for w in re.findall(r"[a-zA-Z]{4,}", fact.lower())][:GENERALIZE_MAX_KEYWORDS]
                    self.mind.memory.remember(fact, mentions=kws or None, source="general", person=pid or "")
                    learned += 1
                storage.mark_consolidated([e.id for e in cluster], clock.now(), CONSOLIDATE_FADE)
        return learned

    def note_experience(self, amount: float = 1.0) -> None:
        self._sleep_pressure = getattr(self, "_sleep_pressure", 0.0) + amount

    def sleep_due(self, now: float | None = None) -> bool:
        now = clock.now() if now is None else now
        pressure = getattr(self, "_sleep_pressure", 0.0)
        if pressure <= 0.0 or getattr(self, "processing", False):
            return False
        quiet = now - getattr(self, "_last_user_at", 0.0) >= SLEEP_IDLE_S
        awake = now - getattr(self, "_last_sleep", now)
        return (pressure >= SLEEP_PRESSURE and quiet) or awake >= SLEEP_MAX_S

    def _accept_narrative(self, narrative: str) -> bool:
        """Self-continuity: a new self-story close to the current one replaces it;
        a far-off one must come back several sleeps in a row first, so identity
        changes the way a person's does (slowly), not with each night's reading."""
        import numpy as np
        old = getattr(self.identity, "self_narrative", "") or ""
        ab = self.autobiography
        try:
            told = " ".join(o.content for o in self.mind.memory.storage.all_observations()
                            if o.source in ("lived", "general"))
        except Exception:
            told = ""
        taken = borrowed(narrative, told, own=f"{getattr(self.identity, 'name', '')} {getattr(self.identity, 'persona', '')}")
        if taken:
            logging.info("self-story borrows from what people told me (%s); kept the current one", ", ".join(taken))
            return False
        if not old.strip():
            ab.drift_streak = 0
            return True
        a, b = self._embed(old), self._embed(narrative)
        sim = (float(np.dot(a, b) / ((np.linalg.norm(a) * np.linalg.norm(b)) or 1.0))
               if a is not None and b is not None else 1.0)
        if sim >= NARRATIVE_MIN_SIM:
            ab.drift_streak = 0
            return True
        ab.drift_streak += 1
        if ab.drift_streak >= NARRATIVE_PERSIST:
            ab.drift_streak = 0
            return True
        logging.info("self-story too far from the current one (%.2f); kept the current one", sim)
        return False

    def consolidate_once(self, skip=frozenset()):
        """One night's sleep: every consolidation pass, in order, each fail-soft on
        its own. `skip` names passes to leave out (the Proving Ground ablates
        them); see CONSOLIDATION_PASSES. Returns what each pass did, and records
        it to telemetry."""
        skip = frozenset(skip or ())
        unknown = skip - set(CONSOLIDATION_PASSES)
        if unknown:
            raise ValueError(f"unknown consolidation passes: {sorted(unknown)}")
        stats = {}
        if self.mind is None:
            return stats
        from Memory_Drive.Episodic.episodic import EpisodicMemory
        self._sleep_pressure, self._last_sleep = 0.0, clock.now()

        if "decay" not in skip:
            try:
                # How much Alpha retains is part of its temperament
                # (conscientious minds hold on longer); default otherwise.
                identity = getattr(self, "identity", None)
                decay = identity.temperament.memory_retention if identity else DEFAULT_RETENTION
                removed = self.mind.consolidate(decay=decay, floor=DECAY_FLOOR)
                self.mind.memory.checkpoint()  # fold WAL into the main DB file
                stats["decayed_links"] = removed
                logging.info(f"Memory consolidated (pruned {removed} faded links).")
            except Exception as e:
                logging.error(f"Consolidation error: {e}")

        # Phase 2: reflect on recent life into an autobiographical chapter,
        # and let it refresh the living self-narrative.
        if "autobiography" not in skip:
            try:
                # The story of its life is made from what it lived, not what it read.
                episodes = EpisodicMemory(self.mind.memory).recent(k=AUTOBIO_EPISODES, lived_only=True)
                feeling = self.mind.affect.emotion() if getattr(self.mind, "affect", None) else None
                llm = LazyLLM()
                wrote = bool(self.autobiography.write_chapter(episodes, feeling, llm))
                stats["chapter"] = wrote
                if wrote:
                    narrative = self.autobiography.distill_narrative(llm)
                    if narrative and self.identity is not None and self._accept_narrative(narrative):
                        self.identity.update_self_narrative(narrative)
                        self.identity.save(state_path("alpha_identity.json"))
                    self.autobiography.save()
            except Exception as e:
                logging.error(f"Autobiography update error: {e}")

        try:
            self.drives.tick(self.consolidation_interval)
            self.drives.save()
        except Exception as e:
            logging.error(f"Drives tick error: {e}")

        # Phase 4: sleep-like replay, generalization, and conservative pruning.
        epi = EpisodicMemory(self.mind.memory)
        if "replay" not in skip:
            try:
                # Replay: re-activate salient recent episodes (strengthens their links).
                # Phase 11: new with old. Older important episodes are rehearsed
                # alongside the recent ones, so new learning does not wear them away.
                recent = epi.recent(k=REPLAY_EPISODES)
                n_old = int(round(REPLAY_OLD_SHARE * len(recent)))
                old = epi.older(n_old, skip_recent=REPLAY_EPISODES,
                                rng=random.Random(len(self.mind.memory.storage.all_observations())))
                for ep in recent + old:
                    self.mind.memory.recall(ep.text[:REPLAY_CUE_CHARS])
                stats["replayed_old"] = len(old)
            except Exception as e:
                logging.error(f"Replay error: {e}")
        if "generalize" not in skip:
            try:
                # 15-D: systems consolidation. What was lived and replayed becomes
                # lasting facts about each person; the episodes fade faster.
                learned = self.consolidate_people()
                stats["facts"] = learned
            except Exception as e:
                logging.error(f"Generalize error: {e}")
        if "prune" not in skip:
            try:
                # Prune: conservatively forget faded, old, unretrieved memories.
                import time as _t
                removed = self.mind.memory.storage.prune_conservative(
                    clock.now(), self.forgetting.base_halflife, self.forgetting.retention_k,
                    self.forgetting.min_age, self.forgetting.keep_recalls,
                    capacity=self.forgetting.capacity)
                stats["pruned"] = removed
                if removed:
                    logging.info(f"Forgetting: pruned {removed} faded memories.")
            except Exception as e:
                logging.error(f"Prune error: {e}")
        if "read" not in skip:
            # Phase 8a: read before organizing, so tonight's new concepts join
            # the hierarchy in the same sleep.
            try:
                if getattr(self, "reading", None) is not None:
                    with self.mind_lock:
                        stats["read"] = self.reading.read(READ_PER_SLEEP)
            except Exception as e:
                logging.error(f"Reading error: {e}")
        if "hierarchy" not in skip:
            # Phase 7.4: clean duplicate concepts, then grow the hierarchy.
            try:
                mem = self.mind.memory
                merged = mem.merge_duplicate_concepts()
                llm = LazyLLM()
                parents = mem.build_hierarchy(
                    namer=lambda names: _name_category(names, llm))
                stats["merged"], stats["parents"] = merged, parents
                if merged or parents:
                    logging.info(
                        f"Hierarchy: merged {merged} concepts, "
                        f"added {parents} category parents.")
            except Exception as e:
                logging.error(f"Hierarchy consolidation error: {e}")
        try:
            self.mind.memory.checkpoint()
        except Exception as e:
            logging.error(f"Checkpoint error: {e}")

        # Phase 7.5: the predictive organ sleeps too, replaying its surprising
        # transitions; a replay that hurts held-out skill is rolled back.
        if "pc_replay" not in skip:
            try:
                pc = getattr(self.workspace, "predictor", None) if self.workspace else None
                if pc is not None and hasattr(pc, "replay"):
                    with self.mind_lock:
                        if hasattr(pc, "pretrain") and not pc.pretrain_done:
                            pre = pc.pretrain()
                            stats["pc_pretrain"] = pre
                            logging.info(f"Predictive pretraining: {pre}")
                        r = pc.replay(extra=self._sleep_sequences()) if hasattr(pc, "learn_aside") \
                            else pc.replay()
                        pc.save(replay=True)
                    self._log_predictor("sleep", r)
                    stats["pc_replay"] = r
                    logging.info(f"Predictive replay: {r}")
            except Exception as e:
                logging.error(f"Predictive replay error: {e}")

        # Phase 5: default-mode wandering dream a new connection between two
        # distant memories, integrate it, and (occasionally, drive-gated) share it.
        if "dream" not in skip:
            try:
                if self.wanderer is not None:
                    dream = self.wanderer.wander(LazyLLM())
                    stats["dreamed"] = dream is not None
                    if dream is not None:
                        self.wanderer.integrate(dream)
                        # a slow baseline pull so mood self-stabilizes between sessions
                        if self.regulator is not None and getattr(self.mind, "affect", None) is not None:
                            self.regulator.regulate(self.mind.affect)
                        # occasionally voice the musing, gated by the drive cooldown;
                        # a sandboxed (background=False) mind never speaks unprompted
                        if (self.background and self.drives is not None
                                and self.workspace is not None
                                and not self.suspended and not self.processing
                                and self.drives.impulse() is not None):
                            seed = render("core/share_dream", dream=dream.text)
                            with self.mind_lock:
                                line = self.workspace.self_initiate(seed)
                            if line:
                                self.say(line)
                        self.mind.memory.checkpoint()
            except Exception as e:
                logging.error(f"Wandering error: {e}")

        try:
            stats["memory"] = dict(self.mind.memory.stats(),
                                   by_source=self.mind.memory.storage.counts_by_source())
        except Exception:
            pass
        telemetry.record("consolidation", skipped=sorted(skip), **stats)
        return stats

    async def run_assistant(self):
        # Give the mind a moment to finish booting before we open the mic.
        await asyncio.sleep(MIC_BOOT_DELAY_S)
        # recognize_speech owns the microphone: it streams finals from OpenVox and
        # acts on wake-word commands until self.listening goes False. It is the
        # single listen loop no busy-wait wrapper, no second stream elsewhere.
        self.recognize_speech()

    def _set_loader(self, visible):
        """No-op headless stand-in for the old window loader indicator."""
        pass

    # Wake words that open a turn. A bare "hey"/"hi" is treated as a greeting.
    WAKE_WORDS = tuple(w.lower() for w in WAKE_WORDS)

    def _command_after_wake(self, text):
        """If the utterance opens with a wake word ('hey'/'hi'), return the command
        that follows it (or the greeting itself if nothing follows); otherwise
        None. Matched on a word boundary so 'history' or 'height' don't trigger."""
        low = text.lower().lstrip()
        for w in self.WAKE_WORDS:
            if low == w or low[:len(w) + 1] in (w + " ", w + ",", w + ".", w + "!", w + "?"):
                rest = text.lstrip()[len(w):].lstrip(" ,.!?").strip()
                return rest if rest else text.strip()
        return None

    def recognize_speech(self):
        """The single microphone loop, on OpenVox streaming STT. Neural VAD gives
        us finalized utterances directly no cloud call, no internet. Every final
        is shown in the window ('heard'), but Alpha only acts on utterances that
        open with a wake word ('hey'/'hi'). While suspended it stays quiet until it
        hears 'unsuspend'. This one stream owns the mic; nothing else opens a
        second one (which would contend for the device). A transient STT stream
        error re-establishes the stream rather than ending listening for good."""
        import time
        logging.info("Listening...")
        _ui("state", "listening")
        external_speak("I'm listening.")

        while self.listening:
            try:
                for event in get_stt_engine().stream():  # live from the microphone
                    if not self.listening:
                        break
                    if event.is_partial:  # skip live partials, act only on finals
                        continue

                    text = (event.text or "").strip()
                    if not text or len(text) < 3:  # Ignore extremely short phrases
                        continue

                    logging.info(f"User said: {text}")
                    _ui("heard", text)   # show everything it recognized, wake word or not

                    # While suspended, the only thing we react to is a resume phrase.
                    if self.suspended:
                        if 'unsuspend' in text.lower():
                            self.activate_assistant()
                        continue

                    command = self._command_after_wake(text)
                    if command is None:
                        logging.info("No wake word ('hey'/'hi'); not acting.")
                        continue

                    self.processing = True
                    _ui("state", "thinking")
                    logging.info(f"Recognized command: {command}")
                    self.think(command)
                    _ui("state", "listening")
                    self.processing = False
            except Exception as e:
                logging.error(f"Speech recognition error: {e}; restarting listen loop")
                time.sleep(1)

        return None

    def extract_link(self, response):
        import re
        """Extract the link from the response text"""
        
        match = re.search(r"Link: (\S+)", response)
        return match.group(1) if match else None

    def open_link(self, link):
        import webbrowser
        """Open the extracted link in the web browser"""
        webbrowser.open(link)

    def remember_this(self, command):
        """Store what the user asked to remember, straight into GraphMemory. No
        spoken yes/no handshake works identically for voice and the window."""
        try:
            memory_data = self.extract_memory_data(command)
            if not memory_data:
                self.say("There was nothing to remember.")
                return
            self.log_memory(memory_data)
            self.store_short_term_memory(memory_data)
            self.update_memories(memory_data)
            self.say(f"I'll remember that: {memory_data}")
        except Exception as e:
            logging.error(f"An error occurred while storing a memory: {e}")

    def get_speech_input(self):
        """Use OpenVox streaming STT to get a single spoken response from the
        user. Returns the first finalized utterance."""
        logging.info("Listening for response...")
        try:
            for event in get_stt_engine().stream():
                if event.is_partial:
                    continue
                response = (event.text or "").lower().strip()
                if response:
                    logging.info(f"User said: {response}")
                    return response
        except Exception as e:
            external_speak(f"Sorry, I could not understand your response; {e}")
            return 'no'  # Default to 'no' on any speech recognition issue
        return None

    @staticmethod
    def extract_memory_data(command):
        """Extract the memory data from the command."""
        return command.split("remember", 1)[-1].strip()

    def store_short_term_memory(self, memory_data):
        import time
        """Persist a memory. It now lands in GraphMemory the associative,
        decaying knowledge graph that survives across sessions and is mirrored
        into the legacy SQLite table for backward compatibility."""
        timestamp = int(time.time())  # Use current timestamp as primary key
        self.memory_cursor.execute('''
            INSERT INTO memory (timestamp, memory_data)
            VALUES (?, ?)
        ''', (timestamp, memory_data))
        self.memory_conn.commit()

        # Real memory: store into the graph so it can be associatively recalled
        # and strengthened later. With no LLM extractor attached, seed the concept
        # links from the salient words of the memory.
        if self.mind is not None:
            try:
                mentions = [w for w in re.findall(r"[a-zA-Z]{4,}", memory_data.lower())][:6]
                self.mind.remember(memory_data, mentions=mentions or None)
            except Exception as e:
                logging.error(f"GraphMemory store error: {e}")

    @staticmethod
    def log_memory(memory_data):
        """Log the memory to the console or a file."""
        logging.info(f"Memory Stored: {memory_data}")

    def confirm_memory_storage(self):
        """Confirm that the memory was stored successfully."""
        external_speak("Your memory has been stored successfully.")

    def update_memories(self, memory_data):
        """Update the in-memory list of memories."""
        if 'memories' not in self.__dict__:
            self.memories = []
        self.memories.append(memory_data)

    def remind_users(self):
        """Remind users of all stored memories."""
        if self.memories:
            for memory in self.memories:
                external_speak(f"Remember this: {memory}")

    def clear_memories(self):
        """Clear the legacy short-term list. The GraphMemory graph is left intact
        it is the durable memory and fades by consolidation, not by command."""
        self.memories.clear()
        self.memory_cursor.execute('DELETE FROM memory')
        self.memory_conn.commit()
        self.say("Cleared my short-term notes.")

    def suspend_assistant(self):
        # Just set the flag. The single listen loop (recognize_speech) stays open
        # and, while suspended, reacts only to an 'unsuspend'/'wake' phrase so we
        # never open a second microphone stream that would contend for the device.
        self._set_loader(False)
        self.suspended = True
        external_speak("Assistant suspended.")
        logging.info("Assistant is suspended.")

    def activate_assistant(self):
        self._set_loader(False)
        self.suspended = False
        external_speak("Assistant unsuspended.")
        logging.info("Assistant is unsuspended.")

    def exit(self):
        import sys
        """Shutdown assistant (exit program)."""
        try:
            if self.speak_aloud:
                external_speak("Shutting down.")  # Announce shutdown
            self.log_file.close()  # Close log file if it's open

            # Terminate the program gracefully
            logging.info("Shutting down the assistant.")
            sys.exit(0)  # Ensure a clean exit
            
        except Exception as e:
            logging.error(f"Error while shutting down: {e}")
            sys.exit(1)  # Exit with an error code if shutdown fails

    def think(self, text):
        """Alpha's single entry point. Not a command processor one cognitive
        cycle: perceive the input, recall what it activates in GraphMemory, reason
        with the local model to an action, act, and learn from the prediction
        error. There is no command table to match against.

        Serialized by mind_lock: the voice loop and the GUI both call this, and
        the working graph isn't thread-safe."""
        text = (text or "").strip()
        if not text:
            return
        logging.info(f"Thinking about: {text}")
        from Executive_Drive.Agency.intent import route
        with self.mind_lock:
            # Front gate: genuine action-intent -> the (inhibition-checked) action path;
            # everything else stays conversation. Ambiguous phrasing -> conversation.
            try:
                intent = self.intent_gate.classify(text)
                mode, detail = route(intent, self.inhibition)
            except Exception as e:
                logging.error(f"Intent gate error: {e}")
                mode, detail = "converse", ""
            if mode == "refuse":
                self.say(detail)
                return
            if mode == "act" and self.mind is not None:
                try:
                    # Phase 5: surface (read-only) how practiced this habit is; never
                    # changes which action runs.
                    if self.procedural is not None and intent.action:
                        try:
                            b = self.procedural.bias(intent.action, intent.action)
                            if b > 0:
                                _ui("thought", f"habit: {int(100 * b)}% practiced")
                        except Exception as e:
                            logging.error(f"Procedural bias read failed: {e}")
                    cycle = self.mind.think(text)  # deterministic router runs the handler + learns
                    # Phase 4: the action's verified outcome (did the capability do its
                    # job?) strengthens or weakens the situation->action habit. Not the
                    # tone of the request: a polite request that failed is still a failure.
                    if self.procedural is not None and intent.action:
                        try:
                            ok = bool(getattr(getattr(cycle, "result", None), "success", False))
                            reward = self._reward.evaluate(1.0 if ok else -1.0)
                            self.procedural.reinforce(intent.action, intent.action, reward)
                        except Exception as e:
                            logging.error(f"Procedural reinforce failed: {e}")
                    self.drives.observe(novelty=ACTION_NOVELTY, interacted=True)
                    return
                except Exception as e:
                    logging.error(f"Action path error: {e}")
                    # fall through to conversation on failure
            if self.workspace is not None:
                try:
                    # The workspace owns drive.observe + the same-turn curiosity reflex
                    # for conversation (it has the real novelty and subject).
                    reply = self.workspace.process(text)
                    if reply:
                        self.say(reply)
                    # Phase 5: compose ourselves actively dampen an extreme feeling.
                    if self.regulator is not None and self.mind is not None and getattr(self.mind, "affect", None) is not None:
                        try:
                            strat = self.regulator.regulate(self.mind.affect)
                            if strat:
                                _ui("thought", f"(regulated: {strat})")
                                _ui("feeling", self.mind.affect.emotion())
                        except Exception as e:
                            logging.error(f"Emotion regulation failed: {e}")
                    return
                except Exception as e:
                    logging.error(f"Workspace error: {e}")
            self.respond(text)  # degraded fallback

    def _narrate_cycle(self, cycle):
        """Surface a cognitive cycle as inner monologue: which action Alpha chose,
        and how it feels afterward (the feeling also re-tints the eye). Fails soft
        narration must never break a turn."""
        try:
            if cycle is None:
                return
            action = getattr(getattr(cycle, "decision", None), "action", None)
            feeling = None
            if self.mind is not None and getattr(self.mind, "affect", None) is not None:
                feeling = self.mind.affect.emotion()
            if feeling:
                _ui("feeling", str(feeling))
            bits = []
            if action:
                bits.append(f"chose to {str(action).replace('_', ' ')}")
            if feeling:
                bits.append(f"feeling {feeling}")
            if bits:
                _ui("thought", " · ".join(bits))
        except Exception as e:
            logging.error(f"narrate error: {e}")

    def think_and_reply(self, text):
        """Run one cognitive cycle and return what Alpha would say, so the GUI can
        display the same thought the voice path speaks. The window's input thus
        flows through the full perceive→reason→act→reflect loop and GraphMemory —
        it perceives and learns exactly like the voice channel."""
        text = (text or "").strip()
        if not text:
            return ""
        # Hold the lock across buffer-set + think so a concurrent voice turn can
        # never write into this buffer (and vice versa). Raise `processing` so the
        # background spontaneity/wander loops never interleave a stray second line.
        with self.mind_lock:
            self._reply_buffer = []
            self.processing = True
            self._last_user_at = clock.now()       # reading waits for a quiet spell
            self.note_experience(1.0)
            try:
                self.think(text)
                return "\n".join(self._reply_buffer).strip()
            finally:
                self.processing = False
                self._reply_buffer = None

    def log_message(self, message):
        import datetime
        # Log messages to a file
        self.log_file.write(f"{datetime.datetime.now()}: {message}\n")
        self.log_file.flush()

    def close_log(self):
        # Close the log file
        self.log_file.close()

if __name__ == "__main__":
    print("Alpha is a headless mind. Talk to it with:  python Main.py   Prove it with:  python -m Proof run")
