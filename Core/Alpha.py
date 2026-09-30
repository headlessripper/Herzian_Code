"""Alpha a local, brain-inspired synthetic mind (headless core).

The intelligence lives in the standalone packages (GraphMemory, CognitiveLoop,
WorldModel, LLMRunner) and is wired into the Brain class via mind.py. The
interface is a separate web app (WebUI/); this module never depends on it.
"""
# This is Alpha is the optical part for the brain simulation system. it is the one stop solution for Ai memory simulation it is one of the the most advanced memory simulation pat.h 
import logging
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
warnings.filterwarnings("ignore", category=Warning)
warnings.filterwarnings("ignore", category=UserWarning, module="comtypes")

import threading

from Core.paths import state_path, config_path, log_path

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
    _tts_speed = tts_settings.get("speed")
    voice = tts_settings.get("voice") or "af_heart"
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
    defaults = {"model": "distil-large-v3", "language": "en", "device": None}
    try:
        with open(STT_CONFIG_FILE, "r") as file:
            file_settings = json.load(file)
    except (FileNotFoundError, json.JSONDecodeError):
        logging.info("STT settings file not found or invalid. Using default settings.")
        file_settings = {}
    # File values override defaults (ignore nulls); env var wins over everything.
    merged = {**defaults, **{k: v for k, v in file_settings.items() if v is not None}}
    env_model = os.environ.get("ALPHA_STT_MODEL")
    if env_model:
        merged["model"] = env_model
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
        from Language_Drive.LLMRunner import LocalLLM
        _LOCAL_LLM = LocalLLM()
    return _LOCAL_LLM

def local_llm_chat(prompt, max_tokens=256, temperature=0.2, system=None):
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
        prompt = ("Give ONE short lowercase category noun that names the shared idea "
                  "behind these concepts. Reply with only the word.\n"
                  + ", ".join(child_names[:8]))
        raw = llm.ask(prompt, system="You label concepts with a single category word.",
                      max_tokens=16, temperature=0.0) or ""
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



class Brain:
    def __init__(self):
        super().__init__()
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
        self.speak_aloud = False
        self.processed_commands = set()

        self.memories = []
        self.reminder_interval = 3 * 60 * 60  # 3 hours in seconds
        # Memory is no longer wiped. This is how often the graph is gently decayed
        # (consolidated), not deleted.
        self.consolidation_interval = 60 * 60  # 1 hour in seconds

        # Create cursors
        self.memory_cursor = self.memory_conn.cursor()

        self.log_file = open(log_path("Alpha.log"), "a")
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
        threading.Thread(target=self._spontaneity_loop, daemon=True).start()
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
            persona += (f"\n\nRight now you feel {self.mind.affect.emotion()}. "
                        f"Let that color your tone naturally, without naming it.")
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
            self.identity = Identity.load_or_create(state_path("alpha_identity.json"), llm=LazyLLM())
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

    def _init_workspace(self):
        """Build the Global Workspace Alpha's conversational cognitive core. It
        reuses the mind's durable memory and affect, this individual's identity,
        and the shared local model, and narrates its inner monologue to the UI."""
        self.workspace = None
        if self.mind is None:
            logging.warning("No mind; workspace unavailable (degraded to respond()).")
            return
        try:
            from Executive_Drive.Workspace.workspace import GlobalWorkspace
            from Memory_Drive.Episodic.episodic import EpisodicMemory
            from Memory_Drive.Engine.memory_engine import MemoryController
            from Memory_Drive.Procedural.procedural import ProceduralMemory
            from Memory_Drive.Plasticity.plasticity import FastWeightMemory
            episodic = EpisodicMemory(self.mind.memory, reconsolidator=self.reconsolidator)
            controller = MemoryController(
                memory=self.mind.memory,
                episodic=episodic,
                forgetting=self.forgetting,
                affect=self.mind.affect,
            )
            reasoning_policy = ProceduralMemory(self.mind.memory, relation="reasoning")
            try:
                from Memory_Drive.Plasticity.predictive_coding import PredictiveCodingMemory
                predictor = PredictiveCodingMemory(path=state_path("alpha_pc_net.pt"))
            except Exception as e:
                logging.error("PredictiveCoding unavailable (%s); using FastWeightMemory", e)
                try:
                    predictor = FastWeightMemory(path=state_path("alpha_fastweights.npz"))
                except Exception as e2:
                    logging.error("Failed to build predictor: %s", e2)
                    predictor = None
            appraiser = None
            try:
                from Executive_Drive.Workspace.appraisal import Appraiser
                appraiser = Appraiser(LazyLLM(), self.mind.memory.embedder)
            except Exception as e:
                logging.error("appraiser init failed, running heuristic gates: %s", e)
            thresholds = None
            try:
                from Memory_Drive.Engine.adaptive import ThresholdStore
                thresholds = ThresholdStore(state_path("alpha_thresholds.json"))
            except Exception as e:
                logging.error("threshold store init failed: %s", e)
            self.workspace = GlobalWorkspace(
                llm=LazyLLM(),
                memory=self.mind.memory,
                affect=self.mind.affect,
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
            )
            logging.info("GlobalWorkspace online (MemoryController Gen 1).")
        except Exception as e:
            logging.error(f"Failed to build GlobalWorkspace: {e}")
            self.workspace = None

    def _shutdown_memory(self):
        """Flush and close durable memory on exit so nothing is lost and the DB
        file is complete. Registered with atexit; safe to call more than once."""
        try:
            if self.mind is not None and getattr(self.mind, "memory", None) is not None:
                self.mind.memory.checkpoint()
                self.mind.memory.close()
        except Exception as e:
            logging.error(f"Memory shutdown error: {e}")
        try:
            if getattr(self, "user_model", None) is not None:
                self.user_model.save()
            if getattr(self, "autobiography", None) is not None:
                self.autobiography.save()
        except Exception as e:
            logging.error(f"Phase 2 state flush error: {e}")
        try:
            if getattr(self, "drives", None) is not None:
                self.drives.save()
        except Exception as e:
            logging.error(f"Drives flush error: {e}")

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
        (command) -> outcome label. Runs the real capability; 'assisted' on
        success so the value system is rewarded, an error label otherwise."""
        import inspect
        def handler(command):
            try:
                try:
                    n = len(inspect.signature(fn).parameters)
                except (ValueError, TypeError):
                    n = 1
                fn(command) if n >= 1 else fn()
                return "assisted"
            except Exception as e:
                logging.error(f"capability failed: {e}")
                return "failed"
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
            time.sleep(random.uniform(20.0, 90.0))  # randomized, never a metronome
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
            except Exception as e:
                logging.error(f"Spontaneity loop error: {e}")

    def consolidation_loop(self):
        import time
        """Sleep-like memory consolidation. Replaces the old 24h wipe: instead of
        destroying everything, gently decay the associative graph so weak,
        unreinforced links fade while used knowledge persists. This is forgetting,
        not amnesia the memory now survives across sessions."""
        while True:
            time.sleep(self.consolidation_interval)
            if self.mind is not None:
                try:
                    # How much Alpha retains is part of its temperament
                    # (conscientious minds hold on longer); default otherwise.
                    identity = getattr(self, "identity", None)
                    decay = identity.temperament.memory_retention if identity else 0.98
                    removed = self.mind.consolidate(decay=decay, floor=0.05)
                    self.mind.memory.checkpoint()  # fold WAL into the main DB file
                    logging.info(f"Memory consolidated (pruned {removed} faded links).")

                    # Phase 2: reflect on recent life into an autobiographical chapter,
                    # and let it refresh the living self-narrative.
                    try:
                        from Memory_Drive.Episodic.episodic import EpisodicMemory
                        episodes = EpisodicMemory(self.mind.memory).recent(k=6)
                        feeling = self.mind.affect.emotion() if getattr(self.mind, "affect", None) else None
                        llm = LazyLLM()
                        if self.autobiography.write_chapter(episodes, feeling, llm):
                            narrative = self.autobiography.distill_narrative(llm)
                            if narrative and self.identity is not None:
                                self.identity.update_self_narrative(narrative)
                                self.identity.save(state_path("alpha_identity.json"))
                    except Exception as e:
                        logging.error(f"Autobiography update error: {e}")

                    self.drives.tick(self.consolidation_interval)
                    self.drives.save()

                    # Phase 4: sleep-like replay, generalization, and conservative pruning.
                    try:
                        from Memory_Drive.Episodic.episodic import EpisodicMemory
                        epi = EpisodicMemory(self.mind.memory)
                        # Replay: re-activate salient recent episodes (strengthens their links).
                        for ep in epi.recent(k=5):
                            cue = ep.text[:120]
                            self.mind.memory.recall(cue)
                        # Generalize: distill repeated recent episodes into 0-2 durable facts.
                        recent_text = "\n".join(f"- {e.text}" for e in epi.recent(k=8))
                        if recent_text.strip():
                            facts = local_llm_chat(
                                "From these recent moments, state at most two durable, general "
                                "facts about the user or the world worth remembering long-term. "
                                "One per line, no preamble. If nothing is worth it, reply 'none'.\n\n"
                                + recent_text)
                            for line in (facts or "").splitlines():
                                fact = line.strip("-* ").strip()
                                if fact and fact.lower() != "none" and len(fact) > 8:
                                    kws = [w for w in re.findall(r"[a-zA-Z]{4,}", fact.lower())][:6]
                                    self.mind.memory.remember(fact, mentions=kws or None)
                        # Prune: conservatively forget faded, old, unretrieved memories.
                        import time as _t
                        now = _t.time()
                        removed = self.mind.memory.storage.prune_conservative(
                            now, self.forgetting.base_halflife, self.forgetting.retention_k,
                            self.forgetting.min_age, self.forgetting.keep_recalls)
                        if removed:
                            logging.info(f"Forgetting: pruned {removed} faded memories.")

                        # Phase 7.4: clean duplicate concepts, then grow the hierarchy.
                        try:
                            mem = self.mind.memory
                            merged = mem.merge_duplicate_concepts()
                            llm = LazyLLM()
                            parents = mem.build_hierarchy(
                                namer=lambda names: _name_category(names, llm))
                            if merged or parents:
                                logging.info(
                                    f"Hierarchy: merged {merged} concepts, "
                                    f"added {parents} category parents.")
                        except Exception as e:
                            logging.error(f"Hierarchy consolidation error: {e}")

                        self.mind.memory.checkpoint()
                    except Exception as e:
                        logging.error(f"Deep-memory consolidation error: {e}")

                    # Phase 5: default-mode wandering dream a new connection between two
                    # distant memories, integrate it, and (occasionally, drive-gated) share it.
                    # don't put out to much content when your asked! be direct.
                    
                    
                    try:
                        if self.wanderer is not None:
                            dream = self.wanderer.wander(LazyLLM())
                            if dream is not None:
                                self.wanderer.integrate(dream)
                                # a slow baseline pull so mood self-stabilizes between sessions
                                if self.regulator is not None and getattr(self.mind, "affect", None) is not None:
                                    self.regulator.regulate(self.mind.affect)
                                # occasionally voice the musing, gated by the drive cooldown
                                if (self.drives is not None and self.workspace is not None
                                        and not self.suspended and not self.processing
                                        and self.drives.impulse() is not None):
                                    seed = (f"You just had a wandering thought: {dream.text} "
                                            "Share it briefly, in your own voice.")
                                    with self.mind_lock:
                                        line = self.workspace.self_initiate(seed)
                                    if line:
                                        self.say(line)
                                self.mind.memory.checkpoint()
                    except Exception as e:
                        logging.error(f"Wandering error: {e}")
                except Exception as e:
                    logging.error(f"Consolidation error: {e}")

    async def run_assistant(self):
        # Give the mind a moment to finish booting before we open the mic.
        await asyncio.sleep(10)
        # recognize_speech owns the microphone: it streams finals from OpenVox and
        # acts on wake-word commands until self.listening goes False. It is the
        # single listen loop no busy-wait wrapper, no second stream elsewhere.
        self.recognize_speech()

    def _set_loader(self, visible):
        """No-op headless stand-in for the old window loader indicator."""
        pass

    # Wake words that open a turn. A bare "hey"/"hi" is treated as a greeting.
    WAKE_WORDS = ("hey", "hi")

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
        from Motivation_Drive.Reward.reward import text_valence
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
                    self.mind.think(text)  # deterministic router runs the handler + learns
                    # Phase 4: a successful action strengthens the situation->action habit
                    # (bias only; the intent gate + inhibition above already gated this).
                    if self.procedural is not None and intent.action:
                        try:
                            reward = self._reward.evaluate(text_valence(text))
                            self.procedural.reinforce(intent.action, intent.action, reward)
                        except Exception as e:
                            logging.error(f"Procedural reinforce failed: {e}")
                    self.drives.observe(novelty=0.5, interacted=True)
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
    print("Alpha is a headless mind. Run the web interface with:  python -m Interface.WebUI.server")
