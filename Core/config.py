"""Alpha's settings: every tunable parameter, read from the project's `.env`.

Each module declares its knobs at module level:

    REPLY_TEMPERATURE = setting("ALPHA_WS_REPLY_TEMPERATURE", 0.7,
                                "Sampling temperature for Alpha's conversational reply.")

The value comes from the environment, which `.env` (at the project root) fills
on first import. The default in code is the fallback when a key is absent, and
it fixes the type: bool / int / float / str / list[int|float] (comma-separated
in the file). A real environment variable wins over the file, as with any
dotenv loader.

    python -m Core.config sync      # add every missing key to .env (existing values kept)
    python -m Core.config example   # regenerate .env.example (all keys, defaults, docs)
    python -m Core.config check     # keys in .env that no code reads (typos)

`ALPHA_ENV_FILE` points at a different file; `ALPHA_ENV_FILE=none` loads no
file (the test suite does this, so tests always run on the code defaults).
State files are deliberately NOT settings: their names live in the code.
"""
from __future__ import annotations

import importlib
import os
import pkgutil
import sys
from dataclasses import dataclass

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ENV_PATH = os.path.join(ROOT, ".env")
LOCAL_ENV_PATH = os.path.join(ROOT, ".env.local")   # gitignored, one machine's own values
EXAMPLE_PATH = os.path.join(ROOT, ".env.example")

# Herzian's settings were ALPHA_AC_* (and the app's ALPHA_CODE_*) before the rename; files and environments that
# still use the old names keep working for one release: each old name is read as its HERZIAN_* name.
LEGACY_PREFIXES = (("ALPHA_AC_", "HERZIAN_"), ("ALPHA_CODE_", "HERZIAN_"))


def current_name(key: str) -> str:
    for old, new in LEGACY_PREFIXES:
        if key.startswith(old):
            return new + key[len(old):]
    return key


def adopt_legacy_environ(environ=None) -> list[str]:
    """Copy old-named environment variables to their new names (a new name already set wins)."""
    environ = os.environ if environ is None else environ
    moved = []
    for k in list(environ):
        new = current_name(k)
        if new != k and new not in environ:
            environ[new] = environ[k]
            moved.append(k)
    return moved


_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off", ""}


@dataclass(frozen=True)
class Setting:
    key: str
    default: object
    doc: str
    module: str


_REGISTRY: dict[str, Setting] = {}
_loaded_from: str | None = None


# ---- the .env file ------------------------------------------------------------
def parse_env(text: str) -> dict[str, str]:
    """KEY=VALUE lines; '#' comments; optional 'export '; quotes stripped."""
    out = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[7:].lstrip()
        key, sep, val = line.partition("=")
        key = key.strip()
        if not sep or not key:
            continue
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "'\"":
            val = val[1:-1]
        elif " #" in val:                     # inline comment on an unquoted value
            val = val.split(" #", 1)[0].rstrip()
        out[key] = val
    return out


def _env_file() -> str | None:
    chosen = os.environ.get("ALPHA_ENV_FILE")
    if chosen is not None:
        return None if chosen.strip().lower() in ("", "none") else chosen
    return ENV_PATH


def load_env(path: str | None = None, override: bool = False) -> str | None:
    """Fill os.environ from the .env file (existing variables win unless
    `override`). Returns the file loaded, or None."""
    global _loaded_from
    path = path or _env_file()
    if not path or not os.path.isfile(path):
        return None
    try:
        with open(path, "r", encoding="utf-8-sig") as f:
            values = parse_env(f.read())
    except OSError:
        return None
    for k, v in sorted(values.items(), key=lambda kv: current_name(kv[0]) != kv[0]):   # a new name beats an old one
        k = current_name(k)
        if override or k not in os.environ:
            os.environ[k] = v
    _loaded_from = path
    return path


def _local_env_file() -> str | None:
    """The per-machine override file, unless an explicit env file was chosen
    (ALPHA_ENV_FILE; tests set it to none and see code defaults only)."""
    return None if os.environ.get("ALPHA_ENV_FILE") is not None else LOCAL_ENV_PATH


def user_env_path() -> str | None:
    """The person's own overrides, written by Herzian Code's Settings > Environment: ALPHA_USER_ENV_FILE, else
    settings.env in the app's home (HERZIAN_HOME), else .env.user beside .env. None when an explicit env file
    was chosen (tests see code defaults only)."""
    chosen = os.environ.get("ALPHA_USER_ENV_FILE")
    if chosen:
        return chosen
    if os.environ.get("ALPHA_ENV_FILE") is not None:
        return None
    home = os.environ.get("HERZIAN_HOME") or os.environ.get("ALPHA_CODE_HOME")
    return os.path.join(home, "settings.env") if home else os.path.join(ROOT, ".env.user")


def write_env_value(path: str, key: str, value: str | None) -> None:
    """Set (or with None remove) one KEY=VALUE line in an env file, keeping every other line as it was."""
    lines = []
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8-sig") as f:
            lines = f.read().splitlines()
    out, done = [], False
    for line in lines:
        k = line.strip()
        k = k[7:].lstrip() if k.startswith("export ") else k
        if current_name(k.partition("=")[0].strip()) == current_name(key) and "=" in k and not k.startswith("#"):
            if value is not None and not done:
                out.append(f"{key}={value}")
                done = True
            continue
        out.append(line)
    if value is not None and not done:
        out.append(f"{key}={value}")
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(out).rstrip("\n") + "\n" if out else "")


def load_env_files(shared: str | None = None, local: str | None = None, user: str | None = None) -> list[str]:
    """Load the person's overrides, then .env.local, then .env. Existing variables win, so the precedence is
    real environment > the person's overrides > .env.local (this machine) > .env (shared, committed)."""
    loaded = []
    for path in (user, local, shared):
        if path and os.path.isfile(path):
            load_env(path)
            loaded.append(path)
    if shared in loaded:
        global _loaded_from
        _loaded_from = shared
    return loaded


def loaded_from() -> str | None:
    return _loaded_from


# ---- typed settings -------------------------------------------------------------
def _convert(key: str, raw: str, default):
    try:
        if isinstance(default, bool):
            low = raw.strip().lower()
            if low in _TRUE:
                return True
            if low in _FALSE:
                return False
            raise ValueError("expected true/false")
        if isinstance(default, int):
            try:
                return int(raw)
            except ValueError:
                f = float(raw)                    # "3.0" / "1e3" are fine if whole
                if not f.is_integer():
                    raise
                return int(f)
        if isinstance(default, float):
            return float(raw)
        if isinstance(default, (list, tuple)):
            items = [p.strip() for p in raw.split(",") if p.strip()]
            if any(isinstance(x, str) for x in default):
                kind = str
            elif any(isinstance(x, float) for x in default):
                kind = float
            else:
                kind = int
            out = [kind(p) for p in items]
            return tuple(out) if isinstance(default, tuple) else out
        return raw
    except ValueError as e:
        raise ValueError(f"setting {key}={raw!r} is not a valid "
                         f"{type(default).__name__} ({e})") from None


def setting(key: str, default, doc: str = ""):
    """Declare a tunable and return its value (env/.env, else `default`)."""
    if not key.startswith(("ALPHA_", "HERZIAN_")) and key != "OPENVOX_DISABLE":
        raise ValueError(f"setting keys start with ALPHA_ or HERZIAN_: {key}")
    caller = sys._getframe(1).f_globals.get("__name__", "?")
    prev = _REGISTRY.get(key)
    if prev is not None and prev.default != default:
        raise ValueError(f"{key} declared twice with different defaults "
                         f"({prev.module}: {prev.default!r}, {caller}: {default!r})")
    _REGISTRY[key] = Setting(key, default, doc, prev.module if prev else caller)
    raw = os.environ.get(key)
    if raw is None and key.startswith("HERZIAN_"):      # an old-named variable set after this module loaded
        raw = next((os.environ[o + key[8:]] for o, _ in LEGACY_PREFIXES if o + key[8:] in os.environ), None)
    if raw is None:
        return default
    return _convert(key, raw, default)


def registry() -> dict[str, Setting]:
    return dict(_REGISTRY)


def _fmt_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (list, tuple)):
        return ",".join(str(x) for x in v)
    return str(v)


# ---- discovery + file generation ------------------------------------------------
PACKAGES = ["Core", "Memory_Drive", "herzian"]
TOOL_MODULES = ["tools.pc_eval", "tools.pc_capacity", "tools.pc_pretrain", "tools.pc_curricula",
                "tools.quarantine_state", "tools.cortex_server", "tools.build_sidecar", "tools.specialist_server", "Main"]
_SKIP = ("tests", "demo", "__main__", "conftest")


def import_all() -> list[str]:
    """Import every module that can declare settings, so the registry is
    complete. Returns modules that failed to import (for the report)."""
    failed = []
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    # A checkout may not carry every part (main has no herzian app): what is not there is not a failure.
    here = lambda name: os.path.exists(os.path.join(ROOT, *name.split(".")) + ".py") or os.path.isdir(os.path.join(ROOT, *name.split(".")))  # noqa: E731
    names = [n for n in TOOL_MODULES if here(n)]
    for pkg in PACKAGES:
        if not here(pkg):
            continue
        try:
            mod = importlib.import_module(pkg)
        except Exception:
            failed.append(pkg)
            continue
        for info in pkgutil.walk_packages(mod.__path__, prefix=pkg + "."):
            if not any(part in _SKIP or part.startswith("test_")
                       for part in info.name.split(".")):
                names.append(info.name)
    for name in names:
        try:
            importlib.import_module(name)
        except Exception:
            failed.append(name)
    return failed


def _grouped():
    groups: dict[str, list[Setting]] = {}
    for s in sorted(_REGISTRY.values(), key=lambda s: (s.module, s.key)):
        groups.setdefault(s.module, []).append(s)
    return groups


def render_example() -> str:
    lines = ["# Alpha settings. Every tunable parameter in the code, with its default.",
             "# Copy to .env (or run `python -m Core.config sync`) and edit values there.",
             "# Generated by `python -m Core.config example`; do not edit by hand.", ""]
    for module, items in _grouped().items():
        lines.append(f"# ---- {module} " + "-" * max(4, 70 - len(module)))
        for s in items:
            if s.doc:
                lines.append(f"# {s.doc}")
            lines.append(f"{s.key}={_fmt_value(s.default)}")
        lines.append("")
    return "\n".join(lines)


def sync_env(path: str = ENV_PATH) -> list[str]:
    """Append every registered key missing from `path`, grouped by module with
    its doc and default. Existing lines and values are never touched."""
    existing = {}
    if os.path.isfile(path):
        with open(path, "r", encoding="utf-8-sig") as f:
            existing = parse_env(f.read())
    missing = [s for s in _REGISTRY.values() if s.key not in existing]
    if not missing:
        return []
    by_mod: dict[str, list[Setting]] = {}
    for s in sorted(missing, key=lambda s: (s.module, s.key)):
        by_mod.setdefault(s.module, []).append(s)
    chunk = ["", "# ==== Alpha settings (added by `python -m Core.config sync`) ===="]
    for module, items in by_mod.items():
        chunk.append(f"# ---- {module}")
        for s in items:
            if s.doc:
                chunk.append(f"# {s.doc}")
            chunk.append(f"{s.key}={_fmt_value(s.default)}")
    with open(path, "a", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(chunk) + "\n")
    return [s.key for s in missing]


def unknown_keys(path: str = ENV_PATH) -> list[str]:
    if not os.path.isfile(path):
        return []
    with open(path, "r", encoding="utf-8-sig") as f:
        keys = parse_env(f.read())
    return sorted(k for k in keys if k.startswith(("ALPHA_", "HERZIAN_")) and current_name(k) not in _REGISTRY
                  and k not in ("ALPHA_ENV_FILE", "ALPHA_USER_ENV_FILE", "ALPHA_STATE_DIR", "ALPHA_PG_RESULTS"))


def main(argv=None) -> int:
    argv = list(sys.argv[1:] if argv is None else argv)
    cmd = argv[0] if argv else "check"
    failed = import_all()
    if failed:
        print("could not import (their settings are not listed): " + ", ".join(failed))
    if cmd == "example":
        with open(EXAMPLE_PATH, "w", encoding="utf-8", newline="\n") as f:
            f.write(render_example())
        print(f"wrote {len(_REGISTRY)} settings to {EXAMPLE_PATH}")
    elif cmd == "sync":
        added = sync_env()
        print(f"added {len(added)} missing settings to {ENV_PATH}" if added
              else f"{ENV_PATH} already has every setting")
    elif cmd == "check":
        bad = unknown_keys()
        print(f"{len(_REGISTRY)} settings registered; .env loaded from {loaded_from()}")
        if bad:
            print("keys in .env that no code reads: " + ", ".join(bad))
            return 1
    else:
        print(__doc__)
        return 2
    return 0


adopt_legacy_environ()
load_env_files(_env_file(), _local_env_file(), user_env_path())

if __name__ == "__main__":
    # `python -m Core.config` runs a second copy of this file; the settings are
    # registered on the imported Core.config, so hand over to that one.
    from Core.config import main as _main
    raise SystemExit(_main())
