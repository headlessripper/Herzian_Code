"""IntentGate + InhibitionControl the front gate of the turn.

IntentGate decides, deterministically and with high precision, whether an utterance
is a genuine ACTION request (and which action + argument) or ordinary conversation.
InhibitionControl is the veto: it refuses destructive or sensitive actions. `route`
combines them into the decision Brain.think acts on. Ambiguous phrasing always stays
conversation this is what keeps action-selection from ever hijacking talk again.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

from Core.config import setting

MATCH_CONFIDENCE = setting("ALPHA_INTENT_MATCH_CONFIDENCE", 0.9,
                           "Confidence of an action intent matched by the gate's rules.")


@dataclass
class Intent:
    is_action: bool
    action: str | None
    args: str
    confidence: float


@dataclass
class Verdict:
    allow: bool
    reason: str


# Known benign apps that can be launched. Shells and power tools are excluded.
_KNOWN_APPS = {
    "notepad", "calculator", "calc", "paint", "explorer", "file explorer", "files",
    "camera", "photos", "music", "spotify", "word", "excel", "powerpoint", "outlook",
    "mail", "maps", "clock", "calendar", "browser", "chrome", "edge", "firefox",
    "settings",
}

# Ordered (action, compiled pattern). First match wins. Patterns are anchored at the
# start (^) so mid-sentence uses of the verbs ("open up about...") don't trigger.
_PATTERNS: list[tuple[str, re.Pattern]] = [
    ("web_search", re.compile(r"^\s*(?:search(?:\s+for)?|google|look\s+up)\s+(?P<args>.+)$", re.I)),
    ("open_app", re.compile(r"^\s*(?:open|launch|start)\s+(?P<args>[\w .-]+?)\s*$", re.I)),
    ("delete", re.compile(r"^\s*(?:delete|erase|format|wipe|uninstall)\s+(?P<args>.+)$", re.I)),
    ("set_reminder", re.compile(r"^\s*(?:remind\s+me\s+to|set\s+a\s+reminder\s+to)\s+(?P<args>.+)$", re.I)),
    ("set_reminder", re.compile(r"^\s*set\s+an?\s+alarm\s+(?P<args>.+)$", re.I)),
    ("remember_this", re.compile(r"^\s*remember\s+(?:that\s+)?(?P<args>.+)$", re.I)),
    # NOTE: no "recall" action. Recall is a conversational reflex, not a chosen
    # action ("Conversation is what the mind does; recall ... [is a] reflex around
    # it, not [a] chosen action" workspace.py). "What do you remember about X"
    # is a question: it stays conversation so the MemoryController's relevance gate
    # and gist framing compose one grounded reply, instead of the old action-path
    # handler that dumped raw episode transcripts (one utterance per memory).
    ("suspend", re.compile(r"^\s*(?:suspend|go\s+to\s+sleep|stand\s+by)\s*$", re.I)),
]

# Destructive / sensitive substrings -> Alpha refuses (never performs these).
_DENY = (
    "delete", "erase", "format", "wipe", "uninstall", "shut down", "shutdown",
    "password", "credential", "log in", "sign in",
    "buy", "sell", "transfer", "pay ", "wire ", "purchase",
    "registry", "firewall", "system settings", "security setting", "disable antivirus",
    "kill", "taskkill", "end task", "end all task",
)


class IntentGate:
    def classify(self, user_text: str, appraisal=None) -> Intent:
        text = (user_text or "").strip()
        if not text:
            return Intent(False, None, "", 0.0)
        if appraisal is not None and getattr(appraisal, "intent", None) in {"problem", "question"}:
            # A recognised problem/question is conversation that must be ATTEMPTED,
            # not matched to an app-launch regex. Return non-action; routing to the
            # reasoning path happens in the workspace via needs_reasoning. The
            # InhibitionControl veto still runs downstream on whatever route() does
            # with this Intent it is never bypassed.
            return Intent(False, None, "", 0.0)
        for action, pat in _PATTERNS:
            m = pat.match(text)
            if m:
                args = (m.groupdict().get("args") or "").strip()
                # For open_app, only treat as action if the app is in the known apps allowlist
                if action == "open_app":
                    if args.lower() not in _KNOWN_APPS:
                        # Not a known app; treat as conversation to avoid phrasal verb false positives
                        continue
                return Intent(True, action, args, MATCH_CONFIDENCE)
        return Intent(False, None, "", 0.0)


class InhibitionControl:
    def review(self, intent: Intent) -> Verdict:
        if not intent.is_action:
            return Verdict(True, "")
        haystack = f"{intent.action} {intent.args}".lower()
        for bad in _DENY:
            if bad in haystack:
                return Verdict(False, "I won't do that it looks destructive or sensitive, "
                                      "so I'd rather you do it yourself.")
        return Verdict(True, "")


def route(intent: Intent, inhibition: InhibitionControl) -> tuple[str, str]:
    """Return (mode, detail): 'act' (run the action), 'refuse' (spoken reason), or
    'converse' (ordinary turn)."""
    if not intent.is_action:
        return ("converse", "")
    verdict = inhibition.review(intent)
    if not verdict.allow:
        return ("refuse", verdict.reason)
    return ("act", intent.action or "")
