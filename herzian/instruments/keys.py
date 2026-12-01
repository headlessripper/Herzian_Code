"""Provider keys live in the OS credential store (Windows Credential Manager, macOS
Keychain, Secret Service), never in .env or state/. The llama-server key stays in
.env.local as ALPHA_LLM_API_KEY, as Nate chose."""
from __future__ import annotations

import logging

from Core.config import setting

SERVICE = setting("ALPHA_AC_KEYRING_SERVICE", "alpha-code", "Credential-store service name for provider keys.")

log = logging.getLogger("alpha.code.keys")


def _kr():
    import keyring
    return keyring


def set_key(provider: str, key: str) -> None:
    _kr().set_password(SERVICE, provider, key)


def get_key(provider: str) -> str:
    try:
        return _kr().get_password(SERVICE, provider) or ""
    except Exception as e:                       # no backend on this machine
        log.error("credential store unavailable: %s", e)
        return ""


def delete_key(provider: str) -> None:
    try:
        _kr().delete_password(SERVICE, provider)
    except Exception:
        pass


def has_key(provider: str) -> bool:
    return bool(get_key(provider))
