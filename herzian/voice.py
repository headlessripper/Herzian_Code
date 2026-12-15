"""Voice, through OpenVox (Zashiron's offline voice engine): Herzian reads its replies aloud with OpenVox's Kokoro
voices and hears the person with OpenVox's faster-whisper speech recognition. Everything runs on this machine.

The models download once, the first time voice is used (pinned and checksummed, resumable, with progress):
    kokoro-v1.0.onnx + voices-v1.0.bin      speaking (into OpenVox's own cache, where OpenVox looks for them)
    faster-whisper-small                    listening (into the models folder, under voice/)

The app does the audio: it records the microphone and plays what this module synthesizes, so the overlay's
visualizer follows the real signal. Speech goes out as `voice.audio` events, one per sentence or so, so the
first words play while the rest is still being made."""
from __future__ import annotations

import base64
import io
import logging
import os
import re
import threading
import time
import uuid
import wave

from Core.config import setting

from .models.bundled import Pinned, fetch, user_models_dir

log = logging.getLogger(__name__)

VOICE_DEFAULT = setting("HERZIAN_VOICE_DEFAULT", "af_heart", "OpenVox voice Herzian speaks with unless Settings > Voice picks another.")
VOICE_SPEED = setting("HERZIAN_VOICE_SPEED", 1.0, "Speaking speed (1.0 = natural) unless Settings > Voice sets another.")
VOICE_DEVICE = setting("HERZIAN_VOICE_DEVICE", "auto",
                       "Where OpenVox runs: auto (the GPU broker moves speech recognition to the GPU when it has room), cpu, or cuda.")
STT_LANGUAGE = setting("HERZIAN_STT_LANGUAGE", "", "Language the person speaks, as a code like en ('' = detect it).")
STT_COMPUTE = setting("HERZIAN_STT_COMPUTE", "int8", "faster-whisper compute type on the CPU (int8 is quick there).")
STT_COMPUTE_GPU = setting("HERZIAN_STT_COMPUTE_GPU", "float16", "faster-whisper compute type on the GPU.")
SPEAK_MAX_CHARS = setting("HERZIAN_VOICE_MAX_CHARS", 6000, "Most characters read aloud from one reply; the rest stays on screen.")
SEGMENT_CHARS = setting("HERZIAN_VOICE_SEGMENT_CHARS", 240, "Soft cap on one spoken chunk, so speech starts quickly.")
HEAR_MAX_S = setting("HERZIAN_VOICE_HEAR_MAX_S", 120, "Longest stretch of speech transcribed at once, in seconds.")

_KOKORO = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
_WHISPER_REPO, _WHISPER_REV = "Systran/faster-whisper-small", "536b0662742c02347bc0e980a01041f333bce120"
_HF = "https://huggingface.co/" + _WHISPER_REPO + "/resolve/" + _WHISPER_REV + "/"

SPEAK_PINS = [
    Pinned("thewh1teagle/kokoro-onnx", "model-files-v1.0", "kokoro-v1.0.onnx",
           "7d5df8ecf7d4b1878015a32686053fd0eebe2bc377234608764cc0ef3636a6c5", 325532387, "the voice model", url=_KOKORO + "kokoro-v1.0.onnx"),
    Pinned("thewh1teagle/kokoro-onnx", "model-files-v1.0", "voices-v1.0.bin",
           "bca610b8308e8d99f32e6fe4197e7ec01679264efed0cac9140fe9c29f1fbf7d", 28214398, "the voices", url=_KOKORO + "voices-v1.0.bin"),
]
HEAR_PINS = [
    Pinned(_WHISPER_REPO, _WHISPER_REV, "model.bin",
           "3e305921506d8872816023e4c273e75d2419fb89b24da97b4fe7bce14170d671", 483546902, "speech recognition",
           url=_HF + "model.bin"),
    Pinned(_WHISPER_REPO, _WHISPER_REV, "config.json", "b55496ac7940a7ae47d2c01eab40edfd8701feec1229d9cce3b40014383fb828", 2370, "speech recognition", url=_HF + "config.json"),
    Pinned(_WHISPER_REPO, _WHISPER_REV, "tokenizer.json", "fb7b63191e9bb045082c79fd742a3106a12c99513ab30df4a0d47fa6cb6fd0ab", 2203239, "speech recognition",
           url=_HF + "tokenizer.json"),
    Pinned(_WHISPER_REPO, _WHISPER_REV, "vocabulary.txt", "34ce3fe1c5041027b3f8d42912270993f986dbc4bb34cf27f951e34a1e453913", 459861, "speech recognition",
           url=_HF + "vocabulary.txt"),
]

_ACCENT = {"a": "American", "b": "British"}
_GENDER = {"f": "female", "m": "male"}


def voices() -> list[dict]:
    """OpenVox's built-in voices, named for people: {id, name, accent, gender}."""
    try:
        from openvox.tts.models import voices as ov
        ids = ov()
    except Exception:
        ids = []
    out = []
    for v in ids:
        pre, _, name = v.partition("_")
        out.append({"id": v, "name": name.title(), "accent": _ACCENT.get(pre[:1], ""), "gender": _GENDER.get(pre[1:2], "")})
    return out


_CODE = re.compile(r"```.*?(```|$)", re.S)
_LINK = re.compile(r"!?\[([^\]]*)\]\([^)]*\)")
_URL = re.compile(r"https?://\S+")


def speakable(md: str) -> str:
    """A reply as it should sound: code blocks, tables and URLs are left on screen, Markdown marks are dropped."""
    t = _CODE.sub(" (the code is on screen) ", md or "")
    t = _LINK.sub(r"\1", t)
    t = _URL.sub("a link", t)
    lines = []
    for line in t.splitlines():
        s = line.strip()
        if s.startswith("|") or re.fullmatch(r"[-=*_\s|:]{3,}", s or "x"):
            continue                                       # tables and rules read badly
        s = re.sub(r"^#{1,6}\s*", "", s)
        s = re.sub(r"^([-*+]|\d+[.)])\s+", "", s)
        s = re.sub(r"^>\s?", "", s)
        if s:
            lines.append(s if s[-1] in ".!?:;," else s + ".")
    t = " ".join(lines)
    t = re.sub(r"(\*\*|__|\*|_|~~|`)", "", t)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:int(SPEAK_MAX_CHARS)]


_dlls_added = False


def cuda_dlls() -> None:
    """Let CUDA libraries load from the llama.cpp bundle (cuBLAS and the CUDA runtime ship beside llama-server)."""
    global _dlls_added
    if _dlls_added or os.name != "nt":
        return
    _dlls_added = True
    from .server.runner import _bundled_exe
    for exe in _bundled_exe():
        d = os.path.dirname(exe)
        if os.path.isdir(d) and any(f.lower().startswith("cublas") for f in os.listdir(d)):
            try:
                os.add_dll_directory(d)
            except OSError:
                pass
            os.environ["PATH"] = d + os.pathsep + os.environ.get("PATH", "")
            return


def hear_gpu_ok() -> bool:
    """Speech recognition can run on an NVIDIA GPU here."""
    if str(VOICE_DEVICE) == "cpu":
        return False
    try:
        cuda_dlls()
        import ctranslate2
        return ctranslate2.get_cuda_device_count() > 0
    except Exception:
        return False


def speak_gpu_ok() -> bool:
    """The voice model can run on the GPU here (onnxruntime-gpu with CUDA)."""
    if str(VOICE_DEVICE) == "cpu":
        return False
    try:
        cuda_dlls()
        import onnxruntime
        return "CUDAExecutionProvider" in onnxruntime.get_available_providers()
    except Exception:
        return False


def _wav(audio, rate: int) -> str:
    import numpy as np
    pcm = np.clip(np.asarray(audio, dtype=np.float32) * 32768.0, -32768, 32767).astype("<i2")
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(int(rate))
        w.writeframes(pcm.tobytes())
    return base64.b64encode(buf.getvalue()).decode()


class Voice:
    """Speaking and listening for the app. emit(event) sends to every connected client; settings() is the app's
    settings now (voice.default, voice.speed, voice.language)."""

    def __init__(self, emit, settings=None):
        self.emit = emit
        self._settings = settings
        self._tts = None
        self._stt = None
        self._load = threading.Lock()
        self._jobs: dict[str, threading.Event] = {}
        self._prep: threading.Thread | None = None
        self.progress: dict | None = None
        self.error = ""
        gpu = str(VOICE_DEVICE) == "cuda"
        self.device = {"hear": "gpu" if gpu else "cpu", "speak": "gpu" if gpu else "cpu"}
        self.on_use = None                                   # (helper, ms): tells the GPU broker voice was used

    def set_device(self, part: str, device: str) -> None:
        """Move speech recognition ("hear") or the voice ("speak") to the GPU or CPU; the GPU broker calls this.
        The model reloads there now when it is downloaded, so the next use is quick."""
        with self._load:
            if self.device.get(part) == device and (self._stt if part == "hear" else self._tts) is not None:
                return
            self.device[part] = device
            if part == "hear":
                self._stt = None
            else:
                self._tts = None
        if self.have(part):
            try:
                self._listener() if part == "hear" else self._speaker()
            except Exception:
                with self._load:
                    self.device[part] = "cpu"
                    self._stt = None if part == "hear" else self._stt
                    self._tts = None if part == "speak" else self._tts
                raise

    def _used(self, part: str, ms: float) -> None:
        if self.on_use is not None:
            try:
                self.on_use(f"voice-{part}", ms)
            except Exception:
                pass

    @property
    def settings(self) -> dict:
        s = self._settings() if callable(self._settings) else self._settings
        return s or {}

    # ---- where the models live, and whether they are there -------------------------------------
    @staticmethod
    def speak_dir() -> str:
        from openvox._paths import cache_dir
        return cache_dir("tts/models")

    @staticmethod
    def hear_dir() -> str:
        return os.path.join(user_models_dir(), "voice", "faster-whisper-small")

    def _dir(self, part: str) -> str:
        return self.speak_dir() if part == "speak" else self.hear_dir()

    def _pins(self, part: str) -> list[Pinned]:
        return SPEAK_PINS if part == "speak" else HEAR_PINS

    def have(self, part: str) -> bool:
        try:
            d = self._dir(part)
        except Exception:
            return False
        return all(os.path.isfile(os.path.join(d, p.file)) for p in self._pins(part))

    @staticmethod
    def engine_missing() -> str:
        """'' when OpenVox and its speech engines import; else what is missing."""
        for mod in ("openvox.tts", "kokoro_onnx", "faster_whisper", "numpy"):
            try:
                __import__(mod)
            except Exception as e:
                return f"{mod}: {e}"
        return ""

    def status(self) -> dict:
        why = self.engine_missing()
        return {"available": not why, "why": why, "speak": self.have("speak"), "hear": self.have("hear"),
                "preparing": self.progress, "error": self.error, "voices": voices() if not why else [],
                "default": str(self.settings.get("voice.default") or VOICE_DEFAULT),
                "speed": float(self.settings.get("voice.speed") or VOICE_SPEED),
                "downloadMb": round(sum(p.size for part in ("speak", "hear") if not self.have(part)
                                        for p in self._pins(part)) / 1e6)}

    # ---- first use: download what is missing ---------------------------------------------------
    def prepare(self, parts=("speak", "hear")) -> dict:
        """Download the models voice needs (in the background); voice.progress events report it, voice.status ends it."""
        if self.engine_missing():
            raise ValueError("voice is not available in this build: " + self.engine_missing())
        todo = [(part, p) for part in parts for p in self._pins(part)
                if not os.path.isfile(os.path.join(self._dir(part), p.file))]
        if not todo:
            return self.status()
        if self._prep and self._prep.is_alive():
            return self.status()
        self.error = ""
        self._prep = threading.Thread(target=self._download, args=(todo,), name="voice-prepare", daemon=True)
        self._prep.start()
        return self.status()

    def _download(self, todo) -> None:
        total = sum(p.size for _, p in todo)
        done_before, last = 0, [0.0]
        try:
            for part, p in todo:
                def tick(n, p=p, part=part):
                    t = time.time()
                    if t - last[0] >= 0.2 or n >= p.size:
                        last[0] = t
                        self.progress = {"file": p.file, "role": p.role, "done": done_before + n, "total": total}
                        self.emit({"type": "voice.progress", "progress": self.progress})
                tick(0)
                fetch(p, self._dir(part), tick)
                done_before += p.size
        except Exception as e:
            self.error = str(e)[:300]
            log.warning("voice models did not download: %s", e)
        self.progress = None
        self.emit({"type": "voice.status", "status": self.status()})

    # ---- speaking ------------------------------------------------------------------------------
    def _speaker(self):
        with self._load:
            if self._tts is None:
                from openvox.tts import TTSEngine
                from openvox.tts.config import TTSConfig
                if self.device["speak"] == "gpu":
                    cuda_dlls()
                self._tts = TTSEngine(config=TTSConfig(device="cuda" if self.device["speak"] == "gpu" else "cpu",
                                                       segment_max_chars=int(SEGMENT_CHARS)))
            return self._tts

    def speak(self, text: str, voice: str = "", speed: float | None = None, sid: str = "") -> dict:
        """Start reading `text` aloud; its audio arrives as voice.audio events under the returned id."""
        if not self.have("speak"):
            raise ValueError("the voice model is not downloaded yet")
        words = speakable(text)
        sid = sid or uuid.uuid4().hex[:10]
        if not words:
            self.emit({"type": "voice.audio", "id": sid, "seq": 0, "last": True})
            return {"id": sid, "chars": 0}
        v = voice or str(self.settings.get("voice.default") or VOICE_DEFAULT)
        s = float(speed or self.settings.get("voice.speed") or VOICE_SPEED)
        stop = threading.Event()
        self._jobs[sid] = stop
        threading.Thread(target=self._speak, args=(sid, words, v, s, stop), name="voice-speak", daemon=True).start()
        return {"id": sid, "chars": len(words)}

    def _speak(self, sid: str, words: str, voice: str, speed: float, stop: threading.Event) -> None:
        seq, t0 = 0, time.time()
        try:
            eng = self._speaker()
            try:
                chunks = eng.stream(words, voice=voice, speed=speed)
            except ValueError:                                       # a voice this OpenVox does not have
                chunks = eng.stream(words, voice=str(VOICE_DEFAULT), speed=speed)
            for r in chunks:
                if stop.is_set():
                    break
                if seq == 0:
                    self._used("speak", (time.time() - t0) * 1000)   # time to first sound
                self.emit({"type": "voice.audio", "id": sid, "seq": seq, "audio": _wav(r.audio, r.sample_rate),
                           "rate": r.sample_rate, "last": False})
                seq += 1
        except Exception as e:
            log.warning("speaking failed: %s", e)
            self.emit({"type": "voice.audio", "id": sid, "seq": seq, "last": True, "error": str(e)[:200]})
            return
        finally:
            self._jobs.pop(sid, None)
        self.emit({"type": "voice.audio", "id": sid, "seq": seq, "last": True})

    def stop(self, sid: str = "") -> None:
        for k, ev in list(self._jobs.items()):
            if not sid or k == sid:
                ev.set()

    # ---- listening -----------------------------------------------------------------------------
    def _listener(self):
        with self._load:
            if self._stt is None:
                from faster_whisper import WhisperModel
                from openvox.stt.engine.faster_whisper_backend import FasterWhisperBackend
                b = FasterWhisperBackend.__new__(FasterWhisperBackend)     # OpenVox's backend, on the pinned files
                gpu = self.device["hear"] == "gpu"
                if gpu:
                    cuda_dlls()
                b._model = WhisperModel(self.hear_dir(), device="cuda" if gpu else "cpu",
                                        compute_type=str(STT_COMPUTE_GPU if gpu else STT_COMPUTE))
                self._stt = b
            return self._stt

    def transcribe_file(self, path: str) -> str:
        """The words spoken in an audio file (mp3, wav, m4a ...): the transcribe_audio tool."""
        if not self.have("hear"):
            raise ValueError("speech recognition is not downloaded yet (Settings > Voice)")
        if not os.path.isfile(path):
            raise ValueError(f"no audio file at {path}")
        t0 = time.time()
        lang = str(self.settings.get("voice.language") or STT_LANGUAGE) or None
        segments, info = self._listener()._model.transcribe(path, language=lang, beam_size=1)
        text = " ".join(s.text.strip() for s in segments).strip()
        self._used("hear", (time.time() - t0) * 1000)
        return text or "(no speech found in the file)"

    def transcribe(self, audio_b64: str, rate: int = 16000) -> dict:
        """Words from the person's speech: 16-bit mono PCM (base64) at `rate` Hz."""
        import numpy as np
        if not self.have("hear"):
            raise ValueError("speech recognition is not downloaded yet")
        raw = base64.b64decode(audio_b64 or "")
        pcm = np.frombuffer(raw[: len(raw) // 2 * 2], dtype="<i2").astype(np.float32) / 32768.0
        rate = int(rate or 16000)
        if rate != 16000 and len(pcm):                          # whisper hears at 16 kHz
            n = int(len(pcm) * 16000 / rate)
            pcm = np.interp(np.linspace(0, len(pcm) - 1, n), np.arange(len(pcm)), pcm).astype(np.float32)
        pcm = pcm[: int(HEAR_MAX_S) * 16000]
        if len(pcm) < 1600:                                     # under a tenth of a second: nothing said
            return {"text": ""}
        t0 = time.time()
        lang = str(self.settings.get("voice.language") or STT_LANGUAGE) or None
        res = self._listener().transcribe(pcm, 16000, lang, False)
        ms = int((time.time() - t0) * 1000)
        self._used("hear", ms)
        return {"text": res.text.strip(), "ms": ms}
