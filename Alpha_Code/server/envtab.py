"""Settings > Environment: every tunable Alpha declares (Core.config.setting), shown with its doc and where its
value comes from, and changed by the person without opening a file.

Changes go to the person's own overrides file (Core.config.user_env_path), never to the shared .env or the
machine's .env.local, so an update of the app cannot overwrite them and they can be reset one at a time. A
setting is read when its module loads, so most take effect when the backend restarts. Secrets (keys, tokens,
passwords) are never sent back to the window."""
from __future__ import annotations

import os
import re
import threading

from Core import config

SECRET = re.compile(r"(API_?KEY|TOKEN|SECRET|PASSWORD)", re.I)
_imported = threading.Event()
_lock = threading.Lock()


def _ensure_registry() -> None:
    with _lock:
        if not _imported.is_set():
            try:
                config.import_all()
            except Exception:
                pass
            _imported.set()


def _kind(v) -> str:
    return "bool" if isinstance(v, bool) else "int" if isinstance(v, int) else "float" if isinstance(v, float) \
        else "list" if isinstance(v, (list, tuple)) else "str"


def _read(path: str | None) -> dict[str, str]:
    if not path or not os.path.isfile(path):
        return {}
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            return config.parse_env(f.read())
    except OSError:
        return {}


def _group(module: str) -> str:
    parts = module.split(".")
    return parts[0] if parts[0] != "Alpha_Code" else "Alpha Code" + (f" · {parts[1]}" if len(parts) > 2 else "")


def _item(s: config.Setting, user: dict, local: dict, shared: dict) -> dict:
    secret = bool(SECRET.search(s.key))
    if s.key in user:
        source, raw = "you", user[s.key]
    elif s.key in os.environ and s.key not in local and s.key not in shared:
        source, raw = "environment", os.environ[s.key]
    elif s.key in local:
        source, raw = "this machine", local[s.key]
    elif s.key in shared:
        source, raw = ".env", shared[s.key]
    else:
        source, raw = "default", config._fmt_value(s.default)
    return {"key": s.key, "doc": s.doc, "group": _group(s.module), "module": s.module, "type": _kind(s.default),
            "default": "" if secret else config._fmt_value(s.default), "value": "" if secret else raw,
            "source": source, "secret": secret, "set": bool(raw) if secret else None}


def listing() -> dict:
    _ensure_registry()
    path = config.user_env_path()
    user, local = _read(path), _read(config._local_env_file())
    shared = _read(config._env_file())
    items = [_item(s, user, local, shared) for s in sorted(config.registry().values(), key=lambda s: (s.module, s.key))]
    return {"file": path or "", "items": items}


def change(key: str, value) -> dict:
    """Set one setting for the person (None or "" puts it back to .env / its default)."""
    _ensure_registry()
    reg = config.registry()
    if key not in reg:
        raise ValueError(f"{key} is not one of Alpha's settings")
    path = config.user_env_path()
    if not path:
        raise ValueError("this backend runs with a fixed env file (ALPHA_ENV_FILE); settings cannot be changed here")
    if value is None or value == "":
        config.write_env_value(path, key, None)
        os.environ.pop(key, None)
    else:
        raw = config._fmt_value(value) if not isinstance(value, str) else value.strip()
        if "\n" in raw or "\r" in raw:
            raise ValueError("a setting is one line")
        try:
            config._convert(key, raw, reg[key].default)
        except Exception as e:
            raise ValueError(f"{key} needs a {_kind(reg[key].default)}: {e}") from None
        config.write_env_value(path, key, raw)
        os.environ[key] = raw
    user, local, shared = _read(path), _read(config._local_env_file()), _read(config._env_file())
    return _item(reg[key], user, local, shared)
