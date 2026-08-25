"""Alpha — a local, brain-inspired Windows assistant.

The intelligence lives in the standalone packages (GraphMemory, CognitiveLoop,
WorldModel, LLMRunner) and is wired into the Brain class via mind.py.
"""

from PySide6.QtCore import Qt, QTimer, Signal, QElapsedTimer, QObject, QThreadPool, QRunnable
from PySide6.QtWidgets import QApplication, QWidget, QTextBrowser, QSplashScreen, QLineEdit, QGridLayout, QVBoxLayout
import logging
import re
import os
import pyttsx3
import asyncio
import speech_recognition as sr
import warnings
warnings.filterwarnings("ignore", category=DeprecationWarning)
warnings.filterwarnings("ignore", category=Warning)
warnings.filterwarnings("ignore", category=UserWarning, module="comtypes")

import threading

# One logging config. basicConfig is a no-op once handlers exist, so the previous
# six stacked calls only ever applied the first — this is that one, made explicit.
logging.basicConfig(
    filename='Alpha.log',
    format='%(asctime)s - %(levelname)s - %(message)s',
    level=logging.INFO,
)


def is_admin():
    import ctypes
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except:
        return False


# Shared handle to the main window, toggled by Brain for its busy indicator.
window = None


def set_dark_theme(self):
    """Apply Alpha's dark stylesheet to a widget."""
    self.setStyleSheet("""
    QWidget {
        background-color: #000000;
        color: #ffffff;
    }
    QLineEdit, QTextEdit, QPlainTextEdit, QTextBrowser {
        background-color: #2a2c31;
        color: #ffffff;
        border: none;
        padding: 5px;
        border-radius: 10px;
    }
    QPushButton {
        background-color: #000000;
        color: white;
        font-size: 16px;
        padding: 10px;
        border-radius: 5px;
    }
    QPushButton:hover { background-color: #f50000; }
    QPushButton:pressed { background-color: #FFFFFF; }
    """)


tts_engine = pyttsx3.init()
tts_lock = threading.Lock()
voices = tts_engine.getProperty('voices')

# Initialize the TTS engine and a thread lock
tts_engine = None
tts_lock = threading.Lock()  # Lock for thread-safe TTS

# Load TTS settings from tts_settings.json
TTS_CONFIG_FILE = "tts_settings.json"

def load_tts_settings():
    import json
    try:
        with open(TTS_CONFIG_FILE, "r") as file:
            return json.load(file)
    except (FileNotFoundError, json.JSONDecodeError):
        logging.warning("TTS settings file not found or invalid. Using default settings.")
        return {
            "volume": None,
            "rate": None,
            "voice": None  # No voice selected (can be handled accordingly)
        }

def initialize_tts():
    global tts_engine
    if tts_engine is None:
        tts_engine = pyttsx3.init()
    
    # Load TTS settings from file
    tts_settings = load_tts_settings()
    
    # Get available voices
    voices = tts_engine.getProperty('voices')
    
    # Set the voice based on the saved registry path
    selected_voice_path = tts_settings.get("voice")
    
    if selected_voice_path:
        # Iterate through available voices and match by registry path
        for voice in voices:
            if voice.id == selected_voice_path:
                tts_engine.setProperty('voice', voice.id)
                break
    else:
        # If no voice is set, default to the first available voice
        tts_engine.setProperty('voice', voices[0].id)
    
    # Set volume and rate from settings
    tts_engine.setProperty('rate', tts_settings.get("rate", 180))
    tts_engine.setProperty('volume', tts_settings.get("volume", 1.0))

def external_speak(audio):
    with tts_lock:  # Ensure thread-safe operation of TTS engine
        if tts_engine is None:
            logging.error("TTS engine is not initialized. Reinitializing now...")
            initialize_tts()
        
        if tts_engine:
            tts_engine.say(audio)
            tts_engine.runAndWait()
        else:
            logging.error("Failed to initialize TTS engine.")

# Speech recognition setup (left intact — to be replaced by a single voice
# package in the next phase).
recognizer = sr.Recognizer()
microphone = sr.Microphone()

# --- Local LLM: Alpha.gguf (Llama 3.2 1B Instruct) via llama-cpp-python ---
# Replaces the old OpenRouter cloud calls. Loaded lazily on first use so startup
# stays fast and the model only occupies RAM once something needs it.
_LOCAL_LLM = None

def get_local_llm():
    global _LOCAL_LLM
    if _LOCAL_LLM is None:
        from LLMRunner import LocalLLM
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
    Alpha thinks its way to a decision instead of matching keywords — without
    paying the 1.3GB load cost at startup."""
    def ask(self, *a, **k):
        return get_local_llm().ask(*a, **k)

    def chat(self, *a, **k):
        return get_local_llm().chat(*a, **k)

    def json(self, *a, **k):
        return get_local_llm().json(*a, **k)


class SplashScreen(QSplashScreen):
    def __init__(self):
        from PySide6.QtGui import QPixmap
        """Initialize the splash screen with a given image."""
        splash_pix = pixmap_path = self.find_pixmap('background/icon.png')  # Try to find the icon
        # Set the icon if it's found, otherwise use a fallback
        if pixmap_path:
            QPixmap(pixmap_path)
        else:
            QPixmap('background/icon.png')
        splash_pix = QPixmap(pixmap_path)  # Path to the splash screen image
        super().__init__(splash_pix, Qt.WindowType.FramelessWindowHint)

        # Set up a timer to close the splash screen after 10 seconds
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.close)  # Connect timer to close method
        self.timer.setSingleShot(True)  # Ensures it runs only once
        self.timer.start(30000)  # 10 seconds delay (in milliseconds)

    def find_pixmap(self, icon_name):
        """Attempts to find the icon in and out of the script's directory."""
        script_dir = os.path.dirname(os.path.realpath(__file__))

        possible_paths = [
            os.path.join(script_dir, icon_name),
            os.path.join(script_dir, 'background', icon_name),
            os.path.abspath(os.path.join(script_dir, os.pardir, icon_name)),
        ]

        for path in possible_paths:
            if os.path.exists(path):
                return path

        return None

    def show_splash(self):
        """Show the splash screen while the app is initializing."""
        self.show()
        # No timer here to keep the splash screen open

class _ReplySignals(QObject):
    done = Signal(str)


class _ReplyWorker(QRunnable):
    """Runs one turn off the UI thread so the window never freezes.

    If the Brain is up, the prompt goes through the full cognitive loop
    (`Brain.think_and_reply`) — the window perceives, recalls, reasons, acts and
    *learns* exactly like the voice path, and shows what Alpha would say. Until
    the Brain has finished booting, fall back to a plain model reply."""
    def __init__(self, prompt, brain=None):
        super().__init__()
        self.prompt = prompt
        self.brain = brain
        self.signals = _ReplySignals()

    def run(self):
        try:
            if self.brain is not None and self.brain.mind is not None:
                reply = self.brain.think_and_reply(self.prompt)
            else:
                reply = local_llm_chat(self.prompt)
            reply = reply or "(no response)"
        except Exception as e:
            reply = f"Error: {e}"
        self.signals.done.emit(reply)


class Window(QWidget):
    """Alpha's minimal shell: text in, the local model's reply out.

    The intelligence — associative memory, the cognitive loop, learning — lives in
    Brain/mind. This window is a thin surface onto the local model; `self.loader`
    is the shared busy indicator Brain toggles through the module-level `window`.
    """
    def __init__(self, cli_window=None):
        super().__init__()
        self.cli_window = cli_window
        self.is_dark_mode = True
        self.API_KEY = None
        # Set by Brain.__init__ once it boots (so the window can think through it).
        self.brain = None
        self._build_ui()

    def _build_ui(self):
        from PySide6.QtGui import QFont, QIcon
        self.setWindowTitle('Alpha-X')
        self.setFixedSize(600, 450)

        icon_path = self.find_icon('background/icon.png')
        if icon_path:
            self.setWindowIcon(QIcon(icon_path))

        layout = QGridLayout()
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(15)

        # Busy indicator (Brain toggles this via the shared `window` global).
        self.loader = Loader()
        self.loader.setFixedSize(30, 40)
        self.loader.setVisible(False)
        container = QWidget(self)
        container.setStyleSheet("background-color: #000000; border-radius: 10px;")
        container.setFixedSize(50, 50)
        cl = QVBoxLayout(container)
        cl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        cl.addWidget(self.loader)
        layout.addWidget(container, 4, 0, 1, 3, Qt.AlignmentFlag.AlignCenter)

        # Input
        self.search_bar = QLineEdit(self)
        self.search_bar.setPlaceholderText('Ask Alpha-X')
        self.search_bar.returnPressed.connect(self.execute_command)
        self.search_bar.setStyleSheet(
            "padding: 10px; font-size: 14px; border-radius: 5px; color: #FFFFFF;"
        )
        layout.addWidget(self.search_bar, 0, 0, 1, 2)

        # Output
        self.text_browser = QTextBrowser()
        self.text_browser.setOpenExternalLinks(True)
        self.text_browser.setFont(QFont('Arial', 12))
        layout.addWidget(self.text_browser, 1, 0, 3, 3)

        self.setLayout(layout)
        set_dark_theme(self)

    def execute_command(self):
        """Send the typed prompt through Alpha's cognitive loop on a worker
        thread (so a slow thought never freezes the UI)."""
        user_command = self.search_bar.text().strip()
        if not user_command:
            return
        self.search_bar.clear()
        self.text_browser.append(f"<b>You:</b> {user_command}")
        self.loader.setVisible(True)
        self._worker = _ReplyWorker(user_command, brain=self.brain)
        self._worker.signals.done.connect(self._on_reply)
        QThreadPool.globalInstance().start(self._worker)

    def _on_reply(self, reply):
        self.loader.setVisible(False)
        self.text_browser.append(f"<b>Alpha:</b> {reply}")

    def find_icon(self, icon_name):
        base = os.path.dirname(os.path.realpath(__file__))
        for p in (os.path.join(base, icon_name),
                  os.path.join(base, 'background', icon_name)):
            if os.path.exists(p):
                return p
        return None

    def find_bg_image(self, image_name):
        return self.find_icon(image_name)

    def closeEvent(self, event):
        event.accept()


class Loader(QWidget):
    def __init__(self):
        super().__init__()

        self.setWindowTitle("Speech Simulation Loader")
        self.setFixedSize(100, 100)  # Set a smaller size for the loader
        self.setStyleSheet("background-color: #ffffff; color: #E0E0E0; padding: 10px; border-radius: 5px;")  # Make the background transparent
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Tool)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)

        # Variables for animation
        self.max_radius = 10  # Smaller max radius for the loader
        self.min_radius = 5  # Smaller min radius for the loader
        self.circles = []

        # Use QElapsedTimer for accurate timing in PySide6
        self.time = QElapsedTimer()
        self.time.start()  # Start the timer

        # Create the initial circles for animation
        for i in range(5):
            self.circles.append({
                'radius': self.min_radius,
                'angle': i * (360 / 5)
            })

        # Timer for animation
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update_loader)
        self.timer.start(10)  # Update every 10 ms

    def paintEvent(self, event):
        from PySide6.QtGui import QColor, QPainter, QBrush
        import math
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)

        # Get center position of the window
        center_x = self.width() / 2
        center_y = self.height() / 2

        # Draw each circle with its own properties
        for circle in self.circles:
            # Adjust position based on angle and a circular motion pattern
            x = center_x + math.cos(math.radians(circle['angle'])) * 10  # Adjust for better spacing
            y = center_y + math.sin(math.radians(circle['angle'])) * 10 # Adjust for better spacing

            painter.setPen(Qt.PenStyle.NoPen)

            # Color effect based on radius size
            color = QColor(255, 0, 0)
            color.setAlpha(180)  # Keep the opacity fixed for better effect
            painter.setBrush(QBrush(color))

            # Draw the circle
            painter.drawEllipse(x - circle['radius'] / 2, y - circle['radius'] / 2, circle['radius'], circle['radius'])

    def update_loader(self):
        import math
        # Update each circle to simulate speech-like pulsation
        elapsed_time = self.time.elapsed()  # Get elapsed time in milliseconds
        for circle in self.circles:
            # Simulate a fluctuation similar to speech audio waveforms
            fluctuation = math.sin(elapsed_time / 1000 * 2 * math.pi)  # Sine wave for smooth up/down motion
            circle['radius'] = self.min_radius + fluctuation * (self.max_radius - self.min_radius)

            # Make sure the radius stays within bounds
            circle['radius'] = max(self.min_radius, min(circle['radius'], self.max_radius))

            # Rotate the circle over time for dynamic effect
            circle['angle'] += 3
            if circle['angle'] >= 360:
                circle['angle'] -= 360

        self.update()  # Trigger a repaint

class Brain:
    def __init__(self, json_file="Alarm_sound.json", window=None):
        super().__init__()
        # Initialize SQLite connections
        import sqlite3
        import queue
        self.memory_conn = sqlite3.connect('memory.sqlite')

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
        self.processed_commands = set()

        self.memories = []
        self.reminder_interval = 3 * 60 * 60  # 3 hours in seconds
        # Memory is no longer wiped. This is how often the graph is gently decayed
        # (consolidated), not deleted.
        self.consolidation_interval = 60 * 60  # 1 hour in seconds
        self.sleep_event = threading.Event()
        self.is_sleeping = False
        self.listening_thread = threading.Thread(target=self.listen_for_wake_word, daemon=False)

        # Create cursors
        self.memory_cursor = self.memory_conn.cursor()

        self.log_file = open("Alpha.log", "a")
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

        # Loader set to off
        self.window = window
        if self.window and hasattr(self.window, "loader"):  # Ensure window and loader exist
            self.window.loader.setVisible(False)
            # Hand the window a reference so its input can think through this Brain.
            self.window.brain = self
        else:
            logging.warning("Window or loader not initialized properly.")

        asyncio.run(self.short())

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
        """Everything Alpha says goes through here: it speaks aloud, and if a GUI
        turn is capturing, the text is collected so the window can show it too."""
        if not text:
            return
        if self._reply_buffer is not None:
            self._reply_buffer.append(str(text))
        external_speak(text)

    def respond(self, text):
        """Alpha's default action: answer as *itself*, reasoning over what it
        recalls. The reply is grounded in memory (the recalled concepts) and
        voiced through this individual's persona — so it has a point of view, not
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
        # cycle's prediction error). Don't name it — let it show.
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
            from Identity import Identity
            self.identity = Identity.load_or_create("alpha_identity.json")
            logging.info(f"I am {self.identity.name}. {self.identity.tagline}")
        except Exception as e:
            logging.warning(f"Identity unavailable, running without a persona: {e}")

    def _init_mind(self):
        """Assemble the brain. GraphMemory is Alpha's memory; the cognitive loop,
        reasoning with the local model over what it recalls, drives everything.
        There is no hardcoded command table — Alpha decides what to do by
        thinking. Its temperament (from its identity) tunes value learning,
        planning depth and memory retention. Fails soft."""
        try:
            from mind import AlphaMind
        except Exception as e:
            logging.warning(f"AlphaMind unavailable: {e}")
            self.mind = None
            return
        try:
            # The local model is the reasoner (loaded lazily on first thought).
            self.mind = AlphaMind(memory_path="alpha_graph_memory.sqlite", llm=LazyLLM())
            self._register_capabilities(self.mind)
            self.mind.build()
            # Make the personality causal: push its temperament into the value
            # system, planner and memory so this Alpha thinks like itself.
            if self.identity is not None:
                try:
                    from Identity import apply_to_mind
                    apply_to_mind(self.identity, self.mind)
                except Exception as e:
                    logging.error(f"Failed to apply identity to mind: {e}")
            logging.info(f"AlphaMind online: {self.mind.stats()}")
        except Exception as e:
            logging.error(f"Failed to build AlphaMind: {e}")
            self.mind = None

    def _register_capabilities(self, mind):
        """Expose what Alpha can *do* to the cognitive loop — no keywords, no
        patterns, no command table. The model reasons over the situation and what
        memory recalls, then picks one of these actions. Selection is thinking,
        not string-matching. Handlers return a short outcome label; 'assisted' is
        the goal state that rewards the value system."""
        mind.register("remember_this", self._wrap(
            lambda c: self.remember_this(c.split('remember', 1)[-1].strip())))
        mind.register("recall", self._wrap(self.recall_memories))
        mind.register("clear_memory", self._wrap(self.clear_memories))
        mind.register("suspend", self._wrap(self.suspend_assistant))
        mind.register("exit", self._wrap(self.exit))

        # Default action: answer by reasoning over recalled memory with the local
        # model. This — not a keyword lookup — is how Alpha handles open input.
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
        threading.Thread(target=self.reminder_loop, daemon=False).start()
        threading.Thread(target=self.consolidation_loop, daemon=False).start()

    def reminder_loop(self):
        import time
        """Periodically remind users of their stored memories."""
        while True:
            time.sleep(self.reminder_interval)
            if not self.suspended:
                self.remind_users()

    def consolidation_loop(self):
        import time
        """Sleep-like memory consolidation. Replaces the old 24h wipe: instead of
        destroying everything, gently decay the associative graph so weak,
        unreinforced links fade while used knowledge persists. This is forgetting,
        not amnesia — the memory now survives across sessions."""
        while True:
            time.sleep(self.consolidation_interval)
            if self.mind is not None:
                try:
                    # How much Alpha retains is part of its temperament
                    # (conscientious minds hold on longer); default otherwise.
                    identity = getattr(self, "identity", None)
                    decay = identity.temperament.memory_retention if identity else 0.98
                    removed = self.mind.consolidate(decay=decay, floor=0.05)
                    logging.info(f"Memory consolidated (pruned {removed} faded links).")
                except Exception as e:
                    logging.error(f"Consolidation error: {e}")

    async def run_assistant(self):
        import time
        await asyncio.sleep(10)
        #self.wish_me()

        while True:
            if not self.suspended:
                # Ensure 'window' is initialized before accessing its attributes
                if window is not None:
                    if hasattr(window, "loader"):
                        window.loader.setVisible(False)
                    else:
                        logging.error("Error: 'loader' not found in window!")
                else:
                    logging.error("Error: window is not initialized!")

                command = self.recognize_speech()
                if command:
                    if window is not None and hasattr(window, "loader"):
                        window.loader.setVisible(True)
                    self.think(command)
                        
            time.sleep(0.000001)  # Minimal sleep to prevent 100% CPU usage

    def recognize_speech(self):
        import time
        import urllib.error
        recognizer = sr.Recognizer()
        recognizer.energy_threshold = 500  # Adjust sensitivity
        recognizer.dynamic_energy_threshold = True
        recognizer.pause_threshold = 1.0  # Makes recognition more responsive

        last_text = ""
        wake_words = ["alpha", "hi alpha", "hey alpha", "hay alpha"]  # List of wake words

        with sr.Microphone() as source:
            recognizer.adjust_for_ambient_noise(source, duration=1)  # Calibrate mic
            logging.info("Listening...")
            external_speak("I'm Listening...")

            while self.listening:
                try:
                    # Capture longer phrases to avoid truncation
                    audio = recognizer.listen(source, timeout=None, phrase_time_limit=None)

                    if not self.is_speech(audio):
                        logging.warning("Ignored non-speech audio.")
                        continue

                    logging.info("Speech detected, recognizing...")
                    self.processing = True

                    try:
                        result = recognizer.recognize_google(audio, show_all=True)

                        if not result or "alternative" not in result:
                            logging.warning("Could not understand audio, retrying...")
                            continue

                        # Extract the best full-length transcription
                        text = result["alternative"][0]["transcript"].lower().strip()
                        logging.info(f"User said: {text}")

                        if len(text) < 3:  # Ignore extremely short phrases
                            logging.warning("Captured incomplete speech, retrying...")
                            continue

                        # Check if any wake word is at the beginning of the text
                        for wake_word in wake_words:
                            if text.startswith(wake_word):
                                command = text[len(wake_word):].strip()
                                if command:
                                    window.loader.setVisible(True)
                                    logging.info(f"Recognized command: {command}")
                                    self.think(command)
                                    last_text = command
                                    window.loader.setVisible(False)
                                else:
                                    logging.warning("No command detected after wake word.")
                                break  # Stop checking after detecting a wake word
                        else:
                            logging.warning("No valid wake word detected. Ignoring speech.")

                    except sr.UnknownValueError:
                        logging.warning("Could not understand audio, retrying...")
                        continue  # Retry if recognition fails
                    except sr.RequestError as e:
                        logging.critical(f"Google Speech Recognition request failed: {e}")
                        external_speak("Internet connection required for speech recognition.")
                        logging.error("No internet connection detected. Entering standby mode.")
                        time.sleep(5)  # Wait before retrying to avoid excessive retries
                        continue
                    except urllib.error.URLError:
                        logging.critical("No internet connection. Retrying...")
                        external_speak("Internet connection lost. Please check your connection.")
                        time.sleep(5)
                        continue
                    except TimeoutError:
                        logging.critical("Speech recognition request timed out. Retrying...")
                        external_speak("Request timed out. Please check your internet connection.")
                        time.sleep(5)
                        continue

                    self.processing = False
                    time.sleep(0.5)  # Small delay to avoid immediate reprocessing

                except sr.WaitTimeoutError:
                    continue  # Keep listening if timeout occurs

        return None

    @staticmethod
    def is_speech(audio, threshold=0.000001):
        import numpy as np
        # Get raw data from audio
        audio_data = np.frombuffer(audio.get_raw_data(), np.int16)

        # Normalize audio data to range [0, 1]
        audio_data = np.abs(audio_data) / 32768.0

        # Calculate the average energy of the audio data
        energy = np.mean(audio_data ** 2)

        # Consider it as speech if the energy exceeds the threshold
        return energy > threshold
    
    def extract_link(self, response):
        import re
        """Extract the link from the response text"""
        
        match = re.search(r"Link: (\S+)", response)
        return match.group(1) if match else None

    def open_link(self, link):
        import webbrowser
        """Open the extracted link in the web browser"""
        webbrowser.open(link)

    def main(self):
        import sys
        while True:
            # Read input from stdin
            input_text = sys.stdin.readline().strip()
            if input_text:
                response = self.recognize_speech()
                # Write the response to stdout
                sys.stdout.write(response + "\n")
                sys.stdout.flush()
                # Use the speak function to provide a verbal response
                external_speak(response)

    def remember_this(self, command):
        """Store what the user asked to remember, straight into GraphMemory. No
        spoken yes/no handshake — works identically for voice and the window."""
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
        """Use speech recognition to get a response from the user."""
        recognizer = sr.Recognizer()
        with sr.Microphone() as source:
            logging.info("Listening for response...")
            audio = recognizer.listen(source)
            try:
                # Convert speech to text
                response = recognizer.recognize_google(audio).lower()
                logging.info(f"User said: {response}")
                return response
            except sr.UnknownValueError:
                external_speak("Sorry, I could not understand your response. Please try again.")
                return self.get_speech_input()  # Retry if speech is unclear
            except sr.RequestError as e:
                external_speak(f"Could not request results; {e}")
                return 'no'  # Default to 'no' if there is a speech recognition issue
        return None

    @staticmethod
    def extract_memory_data(command):
        """Extract the memory data from the command."""
        return command.split("remember", 1)[-1].strip()

    def store_short_term_memory(self, memory_data):
        import time
        """Persist a memory. It now lands in GraphMemory — the associative,
        decaying knowledge graph that survives across sessions — and is mirrored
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
        — it is the durable memory and fades by consolidation, not by command."""
        self.memories.clear()
        self.memory_cursor.execute('DELETE FROM memory')
        self.memory_conn.commit()
        self.say("Cleared my short-term notes.")

    def suspend_assistant(self):
        if hasattr(window, "loader"):
            window.loader.setVisible(False) #listening indicator
        self.suspended = True
        external_speak("Assistant suspended.")
        logging.info("Assistant is suspended.")
        self.listen_for_unsuspend()

    def activate_assistant(self):
        if hasattr(window, "loader"):
            window.loader.setVisible(False) #listening indicator
        self.suspended = False
        external_speak("Assistant unsuspended.")
        logging.info("Assistant is unsuspended.")

    def listen_for_unsuspend(self):
        import time
        """Listen for the 'unsuspend' command while the assistant is suspended."""
        while self.suspended:
            with sr.Microphone() as source:
                recognizer.adjust_for_ambient_noise(source)
                if hasattr(window, "loader"):
                    window.loader.setVisible(True)
                audio = recognizer.listen(source)

            try:
                text = recognizer.recognize_google(audio)
                logging.info(f"User said: {text}")

                if 'unsuspend' in text.lower():
                    self.activate_assistant()
            except sr.UnknownValueError:
                logging.error(f"Could not Recognize speeach.")
            except sr.RequestError as e:
                logging.error(f"Could not request results from Google Speech Recognition service; {e}")

            time.sleep(1)  # Small delay to prevent excessive CPU usage

    def recall_memories(self, query=None):
        """Associatively recall from GraphMemory. If a cue is given, spreading
        activation surfaces the most relevant memories; otherwise fall back to
        listing the legacy short-term store."""
        if self.mind is not None and query:
            try:
                result = self.mind.recall(query)
                if result.observations:
                    self.say("Here's what that brings to mind:")
                    for obs in result.observations[:5]:
                        self.say(obs)
                    return
            except Exception as e:
                logging.error(f"GraphMemory recall error: {e}")

        if self.memories:
            self.say("Here are the memories I have:")
            for index, memory in enumerate(self.memories, start=1):
                self.say(f"Memory {index}: {memory}")
        else:
            self.say("I don't seem to have any memories about that right now.")

    def exit(self):
        import sys
        """Shutdown assistant (exit program)."""
        try:
            external_speak("Shutting down assistant.")  # Announce shutdown
            self.log_file.close()  # Close log file if it's open
            
            # Close the UI window safely
            if hasattr(self, 'window') and self.window is not None:
                self.window.close()  # Close PyQt UI window properly
                logging.info("UI window closed successfully.")
            
            # Terminate the program gracefully
            logging.info("Shutting down the assistant.")
            sys.exit(0)  # Ensure a clean exit
            
        except Exception as e:
            logging.error(f"Error while shutting down: {e}")
            sys.exit(1)  # Exit with an error code if shutdown fails

    def think(self, text):
        """Alpha's single entry point. Not a command processor — one cognitive
        cycle: perceive the input, recall what it activates in GraphMemory, reason
        with the local model to an action, act, and learn from the prediction
        error. There is no command table to match against.

        Serialized by mind_lock: the voice loop and the GUI both call this, and
        the working graph isn't thread-safe."""
        text = (text or "").strip()
        if not text:
            return
        logging.info(f"Thinking about: {text}")
        with self.mind_lock:
            if self.mind is not None:
                try:
                    self.mind.think(text)
                    return
                except Exception as e:
                    logging.error(f"Cognitive loop error: {e}")
            # Degraded path (mind failed to build): still answer from memory.
            self.respond(text)

    def think_and_reply(self, text):
        """Run one cognitive cycle and return what Alpha would say, so the GUI can
        display the same thought the voice path speaks. The window's input thus
        flows through the full perceive→reason→act→reflect loop and GraphMemory —
        it perceives and learns exactly like the voice channel."""
        text = (text or "").strip()
        if not text:
            return ""
        # Hold the lock across buffer-set + think so a concurrent voice turn can
        # never write into this buffer (and vice versa).
        with self.mind_lock:
            self._reply_buffer = []
            try:
                self.think(text)
                return "\n".join(self._reply_buffer).strip()
            finally:
                self._reply_buffer = None

    def log_message(self, message):
        import datetime
        # Log messages to a file
        self.log_file.write(f"{datetime.datetime.now()}: {message}\n")
        self.log_file.flush()

    def close_log(self):
        # Close the log file
        self.log_file.close()
    
    def wake(self):
        """Wake up the assistant immediately."""
        if self.is_sleeping:
            logging.info("Waking up the assistant...")
            external_speak("Waking up now...")
            self.is_sleeping = False
            self.sleep_event.set()  # Ensure that any waiting on the sleep event is notified
        else:
            logging.info("The assistant is already awake.")
            external_speak("I am already awake.")

    def listen_for_wake_word(self):
        import time
        """Continuously listen for the wake word."""
        while self.is_sleeping:
            with microphone as source:
                recognizer.adjust_for_ambient_noise(source)
                logging.info("Listening for wake word...")
                if window is not None and hasattr(window, "loader"):
                        window.loader.setVisible(True)
                external_speak("Listening for wake word...")  # Notify that it's listening

                audio = recognizer.listen(source)

            try:
                logging.info("Recognizing...")
                if window is not None and hasattr(window, "loader"):
                        window.loader.setVisible(False)
                text = recognizer.recognize_google(audio)
                logging.info(f"User said: {text}")

                if 'wake' in text.lower():
                    self.wake()  # Wake the assistant up
            except sr.UnknownValueError:
                logging.info("Google Speech Recognition could not understand audio")
            except sr.RequestError as e:
                logging.info(f"Could not request results from Google Speech Recognition service; {e}")

        # Sleep briefly to avoid high CPU usage
        time.sleep(1)

if __name__ == '__main__':
    import sys

    is_admin()
    app = QApplication(sys.argv)

    splash = SplashScreen()
    splash.show_splash()

    # The minimal GUI shell. Assigned to the module global so Brain can toggle
    # its busy indicator.
    window = Window()
    window.show()

    # Run Brain (voice assistant + cognitive loop + GraphMemory) in the
    # background so the UI stays responsive. Brain.__init__ blocks on its own
    # asyncio loop, hence the daemon thread.
    def _run_brain():
        try:
            Brain(window=window)
        except Exception as e:
            logging.error(f"Brain crashed: {e}")

    threading.Thread(target=_run_brain, daemon=True).start()

    sys.exit(app.exec())
