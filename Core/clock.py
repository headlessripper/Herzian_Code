"""Alpha's sense of the time (Phase 15-B).

Every organ that asks "what time is it?" asks here, so the Proving Ground can
live a month in an hour: it moves the clock forward between conversations and
nights, and forgetting, sessions, "3 days ago" and fact expiry all follow.
Real waits (time.sleep), latency timing and web rate limits stay on real time.
With no offset this is exactly time.time()."""
from __future__ import annotations

import time

_offset = 0.0


def now() -> float:
    return time.time() + _offset


def advance(seconds: float) -> float:
    """Move the clock forward (never back)."""
    global _offset
    _offset += max(0.0, float(seconds))
    return now()


def set_to(t: float) -> float:
    """Jump the clock to absolute time `t` (forward only)."""
    global _offset
    _offset = max(_offset, float(t) - time.time())
    return now()


def offset() -> float:
    return _offset


def reset() -> None:
    global _offset
    _offset = 0.0
