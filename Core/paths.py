"""Where Alpha keeps things on disk, resolved from the project root so the mind
boots the same whatever the current working directory is.

  models/  the language cortex (GGUF) and the embedder folder
  state/   this individual's live memories and identity (never reset casually);
           ALPHA_STATE_DIR redirects it (the Proving Ground runs sandboxed minds)
  config/  operator settings (tts_settings.json, stt_settings.json)
  logs/    Alpha.log
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS_DIR = os.path.join(ROOT, "models")
STATE_DIR = os.path.join(ROOT, "state")
CONFIG_DIR = os.path.join(ROOT, "config")
LOG_DIR = os.path.join(ROOT, "logs")


def _in(directory, name):
    os.makedirs(directory, exist_ok=True)
    return os.path.join(directory, name)


def state_dir():  # ALPHA_STATE_DIR: a runtime redirect (sandboxes), not a .env setting
    """The live state directory, or ALPHA_STATE_DIR when set. Read at call time
    so a sandbox can redirect a mind built after the env var changes."""
    return os.environ.get("ALPHA_STATE_DIR") or STATE_DIR


def state_path(name):
    return _in(state_dir(), name)


def config_path(name):
    return _in(CONFIG_DIR, name)


def log_path(name):
    return _in(LOG_DIR, name)
