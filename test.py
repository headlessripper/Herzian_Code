"""Alpha — a local, brain-inspired Windows assistant.

The intelligence lives in the standalone packages (GraphMemory, CognitiveLoop,
WorldModel, LLMRunner) and is wired into the Brain class via mind.py.
"""

from PySide6.QtCore import Qt, QTimer, Signal, QElapsedTimer, QObject, QThreadPool, QRunnable
from PySide6.QtWidgets import QApplication, QWidget, QTextBrowser, QSplashScreen, QLineEdit, QGridLayout, QVBoxLayout, QHBoxLayout, QLabel
import logging
import re
import os
import asyncio

# Load llama_cpp's native library BEFORE openvox. openvox pulls in torch, whose
# bundled runtime DLLs otherwise shadow a dependency of llama.dll and break its
# load with WinError 127 ("specified procedure could not be found"). Importing
# llama_cpp first wins the DLL search order so the local model still loads.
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


# OpenVox is the single, fully-offline voice stack for both speaking (TTS) and
# listening (STT). No cloud, no API keys — audio never leaves the machine.
tts_engine = None
tts_lock = threading.Lock()  # Lock for thread-safe TTS
_tts_speed = None            # cached speaking-rate multiplier (from settings)

# Load TTS settings from tts_settings.json
TTS_CONFIG_FILE = "tts_settings.json"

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

# Speech recognition setup — OpenVox streaming STT (neural VAD, offline). Built
# lazily so startup stays fast and the model only loads once we listen. The model
# is configurable so you can switch it without editing code (see below); it
# defaults to distil-large-v3 (near large-v3 accuracy at a fraction of the cost,
# far more accurate than base, which mis-heard commands in earlier runs).
stt_engine = None

# STT settings live in stt_settings.json (mirrors tts_settings.json):
#   {"model": "distil-large-v3", "language": "en", "device": null}
# model    — tiny | base | small | distil-large-v3 | large-v3
# device   — "cuda" | "cpu" | null (null = auto-detect, CPU fallback)
# The ALPHA_STT_MODEL env var overrides "model" for quick one-off switches.
STT_CONFIG_FILE = "stt_settings.json"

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


def _ui(name, value=""):
    """Narrate an event to the Window if one exists. Qt marshals the emit onto
    the GUI thread, so this is safe to call from Brain's background threads.
    A no-op when running headless (no window)."""
    if window is not None and getattr(window, "signals", None) is not None:
        sig = getattr(window.signals, name, None)
        if sig is not None:
            try:
                sig.emit(value)
            except Exception:
                pass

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
        splash_pix = pixmap_path = self.find_pixmap('UI_Assets/icon.png')  # Try to find the icon
        # Set the icon if it's found, otherwise use a fallback
        if pixmap_path:
            QPixmap(pixmap_path)
        else:
            QPixmap('UI_Assets/icon.png')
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
            os.path.join(script_dir, 'UI_Assets', icon_name),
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


class UISignals(QObject):
    """Thread-safe bridge from Brain (running on a background thread) to the
    Window. Qt marshals each emit onto the GUI thread via a queued connection,
    so Brain can narrate itself from anywhere without touching widgets directly."""
    state = Signal(str)     # 'listening' | 'thinking' | 'speaking' | 'waking'
    heard = Signal(str)     # the raw text STT recognized (whether or not it woke Alpha)
    thought = Signal(str)   # a line of Alpha's inner monologue
    said = Signal(str)      # what Alpha speaks aloud
    feeling = Signal(str)   # current emotion label -> tints the eye


# Map Alpha's feeling to an iris hue so the eye's color *is* its mood.
_FEELING_COLORS = {
    "excited": (255, 90, 40), "happy": (255, 170, 40), "content": (120, 210, 150),
    "calm": (90, 190, 220), "curious": (150, 130, 255), "gloomy": (90, 110, 160),
    "sad": (70, 90, 150), "anxious": (230, 200, 70), "angry": (255, 50, 50),
}
_DEFAULT_IRIS = (255, 40, 40)  # Alpha's signature red


class AlphaEye(QWidget):
    """Alpha, looking back at you through the glass.

    An iris that emerges from darkness rather than a drawn-on cartoon eye: a deep
    radial base, fine seeded fibers, a limbal ring and layered speculars give it
    real depth. Its behavior reads its state — attentive and locked to you when
    listening, wandering and churning while thinking, breathing while it speaks.
    Colour is its mood. The fibers are precomputed with a fixed seed so they hold
    still instead of flickering frame to frame."""
    def __init__(self, parent=None):
        import math, random
        super().__init__(parent)
        self.setMinimumSize(320, 320)
        # Transparent so the iris blends into the window's gradient with no square.
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground)
        self._state = "listening"
        self._iris = _DEFAULT_IRIS
        self._speak_energy = 0.0   # brief bump each time Alpha speaks
        # Stable iris fibers: (angle, inner_frac, outer_frac, alpha, width).
        rng = random.Random(7)
        self._fibers = []
        for _ in range(170):
            self._fibers.append((
                rng.uniform(0, 2 * math.pi),
                rng.uniform(0.18, 0.36),
                rng.uniform(0.70, 0.99),
                rng.randint(14, 66),
                rng.choice([1, 1, 1, 2]),
            ))
        self.time = QElapsedTimer(); self.time.start()
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.update)
        self.timer.start(16)  # ~60fps

    def set_state(self, state):
        self._state = state
        if state == "speaking":
            self._speak_energy = 1.0

    def set_feeling(self, feeling):
        if feeling:
            self._iris = _FEELING_COLORS.get(str(feeling).lower(), self._iris)

    def paintEvent(self, event):
        from PySide6.QtGui import QColor, QPainter, QBrush, QPen, QRadialGradient
        import math
        t = self.time.elapsed() / 1000.0
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)

        w, h = self.width(), self.height()
        cx, cy = w / 2, h / 2
        R = min(w, h) / 2 - 22
        state = self._state
        ir, ig, ib = self._iris
        bright = lambda d: QColor(min(255, ir + d), min(255, ig + d), min(255, ib + d))
        breathe = 0.5 + 0.5 * math.sin(t * 1.4)
        self._speak_energy = max(0.0, self._speak_energy - 0.04)

        # Pupil dilation, gaze drift, and overall "energy" per state.
        if state == "listening":
            dil = 0.30 + 0.04 * math.sin(t * 2.6); gx = gy = 0.0; energy = 0.60
        elif state == "thinking":
            dil = 0.19 + 0.02 * math.sin(t * 7.0)
            gx = 0.08 * math.cos(t * 1.9); gy = 0.06 * math.sin(t * 1.5); energy = 0.45
        elif state == "speaking":
            dil = 0.26 + 0.12 * self._speak_energy; gx = gy = 0.0
            energy = 0.5 + 0.5 * self._speak_energy
        else:  # waking / idle
            dil = 0.16 + 0.04 * breathe
            gx = 0.05 * math.sin(t * 0.6); gy = 0.04 * math.cos(t * 0.5); energy = 0.32

        px = cx + gx * R; py = cy + gy * R
        iris_r = R * 0.66
        p.setPen(Qt.PenStyle.NoPen)

        # 1) atmosphere — a broad, soft mood glow that fades to nothing before the
        # widget edge (radius bounded so it never clips into a visible square).
        gr = min(w, h) * 0.5
        glow = QRadialGradient(cx, cy, gr)
        ga = int(46 * (0.6 + 0.7 * energy))
        glow.setColorAt(0.0, QColor(ir, ig, ib, ga))
        glow.setColorAt(0.42, QColor(ir, ig, ib, ga // 3))
        glow.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setBrush(QBrush(glow))
        p.drawEllipse(int(cx - gr), int(cy - gr), int(2 * gr), int(2 * gr))

        # 2) socket — a soft dark disc so the iris emerges from black (no hard rim).
        socket = QRadialGradient(cx, cy, R * 1.1)
        socket.setColorAt(0.0, QColor(15, 16, 22))
        socket.setColorAt(0.70, QColor(8, 9, 13))
        socket.setColorAt(1.0, QColor(0, 0, 0, 0))
        p.setBrush(QBrush(socket))
        p.drawEllipse(int(cx - R * 1.1), int(cy - R * 1.1), int(R * 2.2), int(R * 2.2))

        # 3) iris base — dark around the pupil, luminous mid, dark limbal edge.
        base = QRadialGradient(px, py, iris_r)
        base.setColorAt(0.00, QColor(int(ir * 0.34), int(ig * 0.34), int(ib * 0.34)))
        base.setColorAt(0.34, bright(28))
        base.setColorAt(0.80, QColor(ir, ig, ib))
        base.setColorAt(1.00, QColor(int(ir * 0.26), int(ig * 0.26), int(ib * 0.26)))
        p.setBrush(QBrush(base))
        p.drawEllipse(int(px - iris_r), int(py - iris_r), int(2 * iris_r), int(2 * iris_r))

        # 4) fine fibers — stable, gently rotating; churn faster while thinking.
        spin = t * (0.9 if state == "thinking" else 0.14)
        for a, inner, outer, alpha, width in self._fibers:
            aa = a + spin
            x1 = px + math.cos(aa) * iris_r * inner; y1 = py + math.sin(aa) * iris_r * inner
            x2 = px + math.cos(aa) * iris_r * outer; y2 = py + math.sin(aa) * iris_r * outer
            c = bright(72); c.setAlpha(int(alpha * (0.7 + 0.6 * energy)))
            p.setPen(QPen(c, width))
            p.drawLine(int(x1), int(y1), int(x2), int(y2))

        # 5) inner glow ring hugging the pupil.
        inner_glow = QRadialGradient(px, py, iris_r * 0.52)
        inner_glow.setColorAt(0.0, QColor(0, 0, 0, 0))
        inner_glow.setColorAt(0.72, QColor(0, 0, 0, 0))
        gc = bright(90); gc.setAlpha(110)
        inner_glow.setColorAt(1.0, gc)
        p.setBrush(QBrush(inner_glow)); p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(int(px - iris_r * 0.52), int(py - iris_r * 0.52), int(iris_r * 1.04), int(iris_r * 1.04))

        # 6) limbal ring — a crisp dark edge, with a faint mood rim inside it.
        p.setBrush(Qt.BrushStyle.NoBrush)
        p.setPen(QPen(QColor(0, 0, 0, 160), max(2, int(iris_r * 0.055))))
        p.drawEllipse(int(px - iris_r), int(py - iris_r), int(2 * iris_r), int(2 * iris_r))
        rim = QColor(ir, ig, ib); rim.setAlpha(90)
        p.setPen(QPen(rim, 1))
        p.drawEllipse(int(px - iris_r * 0.955), int(py - iris_r * 0.955), int(2 * iris_r * 0.955), int(2 * iris_r * 0.955))

        # 7) pupil — near-black, with a faint mood rim.
        pr = iris_r * dil
        p.setBrush(QBrush(QColor(3, 3, 5))); p.setPen(Qt.PenStyle.NoPen)
        p.drawEllipse(int(px - pr), int(py - pr), int(2 * pr), int(2 * pr))
        pc = bright(40); pc.setAlpha(70)
        p.setBrush(Qt.BrushStyle.NoBrush); p.setPen(QPen(pc, 1))
        p.drawEllipse(int(px - pr), int(py - pr), int(2 * pr), int(2 * pr))

        # 8) speculars — a soft sheen plus a crisp catch-light: the spark of life.
        p.setPen(Qt.PenStyle.NoPen)
        sheen = QRadialGradient(px - iris_r * 0.30, py - iris_r * 0.34, iris_r * 0.55)
        sheen.setColorAt(0.0, QColor(255, 255, 255, 55))
        sheen.setColorAt(1.0, QColor(255, 255, 255, 0))
        p.setBrush(QBrush(sheen))
        p.drawEllipse(int(px - iris_r * 0.85), int(py - iris_r * 0.89), int(iris_r * 1.1), int(iris_r * 1.1))
        clr = max(1.6, pr * 0.40)
        p.setBrush(QBrush(QColor(255, 255, 255, 235)))
        p.drawEllipse(int(px - pr * 0.52 - clr), int(py - pr * 0.6 - clr), int(2 * clr), int(2 * clr))
        p.setBrush(QBrush(QColor(255, 255, 255, 90)))
        s2 = clr * 0.5
        p.drawEllipse(int(px + pr * 0.32), int(py + pr * 0.18), int(2 * s2), int(2 * s2))

        # 9) state accents, all rendered outside the iris so they never muddy it.
        if state == "listening":
            for k in range(2):
                phase = ((t * 0.6) + k * 0.5) % 1.0
                rr = iris_r * (1.14 + phase * 0.9)
                p.setBrush(Qt.BrushStyle.NoBrush)
                p.setPen(QPen(QColor(ir, ig, ib, int(85 * (1 - phase))), 1.4))
                p.drawEllipse(int(cx - rr), int(cy - rr), int(2 * rr), int(2 * rr))
        elif state == "thinking":
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(ir, ig, ib, 170), 2))
            start = int((-t * 120) % 360) * 16
            rr = R * 1.04
            p.drawArc(int(cx - rr), int(cy - rr), int(2 * rr), int(2 * rr), start, 62 * 16)
        elif state == "speaking":
            rr = iris_r * (1.12 + 0.10 * self._speak_energy)
            p.setBrush(Qt.BrushStyle.NoBrush)
            p.setPen(QPen(QColor(ir, ig, ib, int(120 * (0.4 + self._speak_energy))), 2))
            p.drawEllipse(int(cx - rr), int(cy - rr), int(2 * rr), int(2 * rr))


class Window(QWidget):
    """Alpha's window: not a chat box but a presence. A living eye watches from
    the glass; beneath it, Alpha names its state, shows what it just heard, and
    streams its own thoughts and replies. Text input still works for a quiet turn.

    Intelligence lives in Brain/mind; the Window subscribes to Brain via `signals`
    (a UISignals) so the cognitive loop can narrate itself onto these widgets from
    its background thread."""
    def __init__(self, cli_window=None):
        super().__init__()
        self.cli_window = cli_window
        self.is_dark_mode = True
        self.API_KEY = None
        # Set by Brain.__init__ once it boots (so the window can think through it).
        self.brain = None
        self.signals = UISignals()
        self._build_ui()
        self._connect_signals()

    def _build_ui(self):
        from PySide6.QtGui import QFont, QIcon
        self.setWindowTitle('Alpha-X')
        self.setFixedSize(560, 700)

        icon_path = self.find_icon('UI_Assets/icon.png')
        if icon_path:
            self.setWindowIcon(QIcon(icon_path))

        # One cohesive dark surface — a whisper of a vertical gradient, scoped to
        # this window so it never bleeds onto the children (which style themselves).
        self.setObjectName("AlphaWindow")
        self.setStyleSheet(
            "#AlphaWindow{background:qlineargradient(x1:0,y1:0,x2:0,y2:1,"
            " stop:0 #0a0b10, stop:1 #050608);}")
        self._accent = _DEFAULT_IRIS

        root = QVBoxLayout(self)
        root.setContentsMargins(34, 30, 34, 26)
        root.setSpacing(10)

        root.addStretch(1)

        # The presence — Alpha's eye, watching. It fills the width so its glow sits
        # on black (no square); height is fixed so min(w,h) drives the eye size.
        self.eye = AlphaEye(self)
        self.eye.setFixedHeight(360)
        root.addWidget(self.eye)

        # State line: what Alpha is doing right now (tinted by its mood).
        self.state_label = QLabel("WAKING")
        self.state_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self._style_state_label(self._accent)
        root.addWidget(self.state_label)

        # What Alpha just heard (live caption of recognized speech).
        self.heard_label = QLabel("")
        self.heard_label.setAlignment(Qt.AlignmentFlag.AlignHCenter)
        self.heard_label.setWordWrap(True)
        self.heard_label.setStyleSheet(
            "color:#dfe2ea; font-family:'Segoe UI'; font-size:17px;"
            " font-weight:300; font-style:italic; padding:4px 12px;")
        root.addWidget(self.heard_label)

        root.addSpacing(6)

        # The thought stream: Alpha's inner monologue and its replies — borderless,
        # floating on the dark so it reads as subtitles, not a chat box.
        self.text_browser = QTextBrowser()
        self.text_browser.setOpenExternalLinks(True)
        self.text_browser.setFont(QFont('Segoe UI', 10))
        self.text_browser.setFrameStyle(0)
        self.text_browser.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.text_browser.setStyleSheet(
            "QTextBrowser{background:transparent; border:none; color:#8a90a0;}"
            "QScrollBar:vertical{background:transparent;width:6px;margin:0;}"
            "QScrollBar::handle:vertical{background:#23262f;border-radius:3px;min-height:24px;}"
            "QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical{height:0;}")
        root.addWidget(self.text_browser, 2)

        # Input — a quiet way to speak to Alpha without the mic.
        self.search_bar = QLineEdit(self)
        self.search_bar.setPlaceholderText('type to Alpha…')
        self.search_bar.returnPressed.connect(self.execute_command)
        self.search_bar.setStyleSheet(
            "QLineEdit{background:#111319; color:#e8eaf0; padding:12px 16px;"
            " font-family:'Segoe UI'; font-size:13px; border:1px solid #1b1e27;"
            " border-radius:13px; selection-background-color:#33240f;}"
            "QLineEdit:focus{border:1px solid rgba(255,120,90,0.55);}")
        root.addWidget(self.search_bar)

        self.setLayout(root)
        # keep the loader name alive for any legacy caller; it's a no-op stand-in.
        self.loader = _LoaderShim(self.eye)

    def _style_state_label(self, accent):
        r, g, b = accent
        self.state_label.setStyleSheet(
            f"color:rgb({r},{g},{b}); font-family:'Segoe UI'; font-size:11px;"
            " font-weight:700; letter-spacing:6px; padding-top:6px;")

    def _connect_signals(self):
        self.signals.state.connect(self._on_state)
        self.signals.heard.connect(self._on_heard)
        self.signals.thought.connect(self._on_thought)
        self.signals.said.connect(self._on_said)
        self.signals.feeling.connect(self._on_feeling)

    # ---- slots (run on the GUI thread) -----------------------------------
    def _on_state(self, state):
        self.eye.set_state(state)
        self.state_label.setText(str(state).upper())

    def _on_feeling(self, feeling):
        self.eye.set_feeling(feeling)
        self._accent = _FEELING_COLORS.get(str(feeling).lower(), self._accent)
        self._style_state_label(self._accent)

    def _on_heard(self, text):
        if text:
            self.heard_label.setText(f"“{text}”")

    def _on_thought(self, text):
        if text:
            self.text_browser.append(
                f"<div style='color:#565b69; margin:3px 0'>— {text}</div>")

    def _on_said(self, text):
        if text:
            r, g, b = self._accent
            self.text_browser.append(
                f"<div style='color:#e7e3df; margin:7px 0; font-size:14px'>"
                f"<span style='color:rgb({r},{g},{b})'>▸ </span>{text}</div>")

    def execute_command(self):
        """Send the typed prompt through Alpha's cognitive loop on a worker
        thread (so a slow thought never freezes the UI)."""
        user_command = self.search_bar.text().strip()
        if not user_command:
            return
        self.search_bar.clear()
        self.text_browser.append(
            f"<div style='color:#6f7688; margin:7px 0; font-size:14px'>"
            f"<span style='color:#464c5b'>you&nbsp;&nbsp;</span>{user_command}</div>")
        self.heard_label.setText(f"“{user_command}”")
        self.signals.state.emit("thinking")
        self._worker = _ReplyWorker(user_command, brain=self.brain)
        self._worker.signals.done.connect(self._on_reply)
        QThreadPool.globalInstance().start(self._worker)

    def _on_reply(self, reply):
        self.signals.state.emit("listening")
        self._on_said(reply)

    def find_icon(self, icon_name):
        base = os.path.dirname(os.path.realpath(__file__))
        for p in (os.path.join(base, icon_name),
                  os.path.join(base, 'UI_Assets', icon_name)):
            if os.path.exists(p):
                return p
        return None

    def find_bg_image(self, image_name):
        return self.find_icon(image_name)

    def closeEvent(self, event):
        event.accept()


class _LoaderShim:
    """Back-compat stand-in for the old `window.loader`. The eye now conveys busy
    state, so setVisible is a no-op that simply nudges the eye's state."""
    def __init__(self, eye):
        self._eye = eye
    def setVisible(self, visible):
        pass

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
        # Phase 2 — Self & Other: metacognition, a model of the user, a life story.
        from Cognition import SelfModel, UserModel, Autobiography
        self.self_model = SelfModel()
        self.user_model = UserModel.load("alpha_user_model.json")
        self.autobiography = Autobiography.load("alpha_autobiography.json")
        # Phase 3 — Motivation & Imagination: drives, imagination, gated agency.
        from Cognition import DriveSystem, IntentGate, InhibitionControl, Simulator
        self.drives = DriveSystem.load("alpha_drives.json")
        self.intent_gate = IntentGate()
        self.inhibition = InhibitionControl()
        self.simulator = Simulator()
        # Phase 4 — Deep Memory: forgetting, reconsolidation, habits.
        from Cognition import ForgettingCurve, Reconsolidator, ProceduralMemory
        self.forgetting = ForgettingCurve()
        self.reconsolidator = Reconsolidator(self.mind.memory) if self.mind is not None else None
        self.procedural = ProceduralMemory(self.mind.memory) if self.mind is not None else None
        # Phase 5 — Spontaneous Mind: dreaming and emotion regulation.
        from Cognition import Wanderer, EmotionRegulator
        self.wanderer = Wanderer(self.mind.memory) if self.mind is not None else None
        self.regulator = EmotionRegulator()
        self._init_workspace()  # conversational cognitive core (Global Workspace)
        threading.Thread(target=self._spontaneity_loop, daemon=True).start()
        import atexit
        atexit.register(self._shutdown_memory)  # durable memory flush on exit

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
        """Everything Alpha says goes through here: it speaks aloud, narrates the
        line to the window, and — during a GUI turn — collects the text so the
        worker can show it. The eye pulses 'speaking' for the duration."""
        if not text:
            return
        gui_turn = self._reply_buffer is not None
        if gui_turn:
            # The GUI worker will display this reply; don't double-narrate it,
            # just capture it.
            self._reply_buffer.append(str(text))
        else:
            _ui("said", str(text))
        _ui("state", "speaking")
        external_speak(text)
        _ui("state", "listening")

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
            self.identity = Identity.load_or_create("alpha_identity.json", llm=LazyLLM())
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

    def _init_workspace(self):
        """Build the Global Workspace — Alpha's conversational cognitive core. It
        reuses the mind's durable memory and affect, this individual's identity,
        and the shared local model, and narrates its inner monologue to the UI."""
        self.workspace = None
        if self.mind is None:
            logging.warning("No mind; workspace unavailable (degraded to respond()).")
            return
        try:
            from Cognition import GlobalWorkspace, EpisodicMemory, MemoryController
            episodic = EpisodicMemory(self.mind.memory, reconsolidator=self.reconsolidator)
            controller = MemoryController(
                memory=self.mind.memory,
                episodic=episodic,
                forgetting=self.forgetting,
                affect=self.mind.affect,
            )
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
        """Expose what Alpha can *do* to the cognitive loop — no keywords, no
        patterns, no command table. The model reasons over the situation and what
        memory recalls, then picks one of these actions. Selection is thinking,
        not string-matching. Handlers return a short outcome label; 'assisted' is
        the goal state that rewards the value system."""
        mind.register("remember_this", self._wrap(
            lambda c: self.remember_this(c.split('remember', 1)[-1].strip())),
            patterns=[r"^\s*remember\s+(?:that\s+)?.+$"])
        mind.register("recall", self._wrap(self.recall_memories),
            patterns=[r"^\s*(?:what\s+do\s+you\s+(?:know|remember)\s+about|recall)\s+.+$"])
        mind.register("clear_memory", self._wrap(self.clear_memories))
        mind.register("suspend", self._wrap(self.suspend_assistant),
            patterns=[r"^\s*(?:suspend|go\s+to\s+sleep|stand\s+by)\s*$"])
        mind.register("exit", self._wrap(self.exit))

        from Cognition import open_app, web_search, schedule_reminder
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
        cadence — Alpha's spontaneity has a human, unpredictable rhythm."""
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
                    self.mind.memory.checkpoint()  # fold WAL into the main DB file
                    logging.info(f"Memory consolidated (pruned {removed} faded links).")

                    # Phase 2: reflect on recent life into an autobiographical chapter,
                    # and let it refresh the living self-narrative.
                    try:
                        from Cognition import EpisodicMemory
                        episodes = EpisodicMemory(self.mind.memory).recent(k=6)
                        feeling = self.mind.affect.emotion() if getattr(self.mind, "affect", None) else None
                        llm = LazyLLM()
                        if self.autobiography.write_chapter(episodes, feeling, llm):
                            narrative = self.autobiography.distill_narrative(llm)
                            if narrative and self.identity is not None:
                                self.identity.update_self_narrative(narrative)
                                self.identity.save("alpha_identity.json")
                    except Exception as e:
                        logging.error(f"Autobiography update error: {e}")

                    self.drives.tick(self.consolidation_interval)
                    self.drives.save()

                    # Phase 4: sleep-like replay, generalization, and conservative pruning.
                    try:
                        from Cognition import EpisodicMemory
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
                        self.mind.memory.checkpoint()
                    except Exception as e:
                        logging.error(f"Deep-memory consolidation error: {e}")

                    # Phase 5: default-mode wandering — dream a new connection between two
                    # distant memories, integrate it, and (occasionally, drive-gated) share it.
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
        # single listen loop — no busy-wait wrapper, no second stream elsewhere.
        self.recognize_speech()

    def _set_loader(self, visible):
        """Toggle the busy indicator if the window and its loader exist."""
        if window is not None and hasattr(window, "loader"):
            window.loader.setVisible(visible)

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
        us finalized utterances directly — no cloud call, no internet. Every final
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
        # Just set the flag. The single listen loop (recognize_speech) stays open
        # and, while suspended, reacts only to an 'unsuspend'/'wake' phrase — so we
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
        from Cognition import route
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
                            self.procedural.record(intent.action, intent.action, success=True)
                        except Exception as e:
                            logging.error(f"Procedural record failed: {e}")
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
                    # Phase 5: compose ourselves — actively dampen an extreme feeling.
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
        — narration must never break a turn."""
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

    # Flush durable memory on a clean Qt quit too, not just at interpreter
    # teardown. window.brain is set by Brain.__init__ once it boots; the
    # guard covers the not-yet-booted case. atexit backup stays registered.
    app.aboutToQuit.connect(
        lambda: window.brain._shutdown_memory() if getattr(window, "brain", None) is not None else None
    )

    sys.exit(app.exec())
