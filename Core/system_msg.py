"""System_MSG: every fixed instruction Alpha sends to its language cortex.

The texts live in System_MSG/ at the project root, one YAML file per organ
(workspace.yaml, self.yaml, ...). Each message has a description, the code
that uses it (used_by), its $placeholders, and its text. Edit `text` to change
how Alpha is instructed; it takes effect on restart.

    msg("<organ>/<message>")              -> the text
    render("<organ>/<message>", key=...)  -> the text with $placeholders filled

Placeholders are string.Template ($name), not str.format, because several
messages contain literal JSON braces. A missing file, message or placeholder
fails loudly rather than sending the cortex a broken instruction."""
from __future__ import annotations

import os
import string
from functools import lru_cache

import yaml

from Core.paths import ROOT

SYSTEM_MSG_DIR = os.path.join(ROOT, "System_MSG")
FIELDS = ("description", "used_by", "placeholders", "text")


@lru_cache(maxsize=None)
def _organ(organ: str) -> dict:
    path = os.path.join(SYSTEM_MSG_DIR, organ + ".yaml")
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    if not isinstance(data, dict):
        raise ValueError(f"{path}: expected a mapping of message names")
    for key, entry in data.items():
        if not isinstance(entry, dict) or not isinstance(entry.get("text"), str):
            raise ValueError(f"{path}: message {key!r} needs a string `text`")
    return data


def entry(name: str) -> dict:
    """The full record (description, used_by, placeholders, text) of a message."""
    organ, _, key = name.partition("/")
    data = _organ(organ)
    if key not in data:
        raise KeyError(f"no system message {key!r} in System_MSG/{organ}.yaml")
    return data[key]


def msg(name: str) -> str:
    """The text of message `name` ("<organ>/<message>")."""
    return entry(name)["text"]


def render(message: str, /, **values) -> str:
    """The message with its $placeholders filled; a missing value raises KeyError.
    Positional-only, so a placeholder may itself be called $name or $message."""
    return string.Template(msg(message)).substitute(**values)


def placeholders(text: str) -> list[str]:
    """The $placeholders a text actually contains."""
    return sorted({m.group("named") or m.group("braced")
                   for m in string.Template.pattern.finditer(text)
                   if m.group("named") or m.group("braced")})


def names() -> list[str]:
    """Every message in System_MSG/, as the names msg() takes."""
    out = []
    for f in sorted(os.listdir(SYSTEM_MSG_DIR)):
        if f.endswith(".yaml"):
            organ = f[:-5]
            out += [f"{organ}/{key}" for key in _organ(organ)]
    return sorted(out)


def reload() -> None:
    """Forget cached files (after editing System_MSG/ in a running process)."""
    _organ.cache_clear()
