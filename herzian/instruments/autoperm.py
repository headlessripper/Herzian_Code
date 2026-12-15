"""Auto permission mode: Herzian decides the asks itself.

In auto mode the gate does not stop for the person on routine work. Every action that would have asked is
classified here:

    danger    irreversible, outward-facing or credential-touching (a push, a publish, rm -rf, a registry edit,
              shutdown, piping a download into a shell, writing a key file)        -> ask the person, always
    routine   work that stays in the project and can be undone (tests, builds, linters, local git,
              installs from the package registries, reading the web)               -> allow
    unclear   anything else: a model judge (the session's cortex) answers ALLOW or ASK when one is attached
              and auto judging is on; without one the gate asks                     -> allow | ask

Folder rules, plan mode, and Settings > Commands > Always ask still win: auto mode only answers asks the
policy would have put to the person. Every decision is logged with its reason, so the record shows why
Herzian went ahead.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Callable

from Core.config import setting

AUTO_JUDGE = setting("HERZIAN_AUTO_JUDGE", True, "In auto permission mode, ask the session's model about actions the rules cannot classify (off: ask the person).")
AUTO_JUDGE_TOKENS = setting("HERZIAN_AUTO_JUDGE_TOKENS", 60, "Reply tokens the auto-permission judge may use.")

# Irreversible, outward or dangerous: the person decides.
DANGER = [
    (r"\bgit\s+push\b", "pushes to a remote"),
    (r"\bgit\s+(?:reset\s+--hard|clean\s+-[a-z]*f|checkout\s+--\s|restore\s+--source|filter-branch|filter-repo)", "discards git work"),
    (r"\bgit\s+(?:branch\s+-D|tag\s+-d|stash\s+(?:drop|clear))\b", "deletes git history"),
    (r"--force\b|\s-f\s+(?:origin|upstream)\b", "forces an overwrite"),
    (r"\brm\s+-[a-z]*r[a-z]*f|\brm\s+-[a-z]*f[a-z]*r|\brmdir\s+/s\b|\bdel\s+/[sq]|Remove-Item\b.*-Recurse", "deletes recursively"),
    (r"\b(?:shutdown|reboot|halt|poweroff|Restart-Computer|Stop-Computer)\b", "restarts the machine"),
    (r"\bformat(?:\.com)?\s+[a-z]:|\b(?:diskpart|mkfs(?:\.\w+)?|Format-Volume|Clear-Disk)\b|\bdd\s+if=", "writes a disk"),
    (r"\breg(?:\.exe)?\s+(?:add|delete|import)\b|Set-ItemProperty\s+-Path\s+HK", "edits the registry"),
    (r"\b(?:sudo|runas|Start-Process\b.*-Verb\s+RunAs)\b", "runs as administrator"),
    (r"(?:curl|wget|iwr|Invoke-WebRequest)\b[^|]*\|\s*(?:sh|bash|iex|Invoke-Expression|python)", "runs a download"),
    (r"\b(?:npm|pnpm|yarn)\s+publish\b|\btwine\s+upload\b|\bcargo\s+publish\b|\bgh\s+release\s+create\b", "publishes a package"),
    (r"\bgh\s+(?:pr\s+(?:create|merge)|issue\s+create|repo\s+(?:create|delete))\b", "acts on GitHub"),
    (r"\b(?:taskkill|kill\s+-9|pkill|Stop-Process)\b", "kills processes"),
    (r"\bdocker\s+(?:rm|rmi|system\s+prune|volume\s+rm)\b|\bkubectl\s+delete\b", "removes containers or resources"),
    (r"\b(?:drop\s+(?:table|database|schema)|truncate\s+table)\b", "drops data"),
    (r"\b(?:npm|pnpm|yarn)\s+(?:i|install|add)\b.*\s-g\b|\bpip\s+install\b.*--(?:user|break-system-packages)", "installs globally"),
    (r"\bchmod\s+-R\s+777\b|\bicacls\b.*/grant\s+Everyone", "opens permissions wide"),
    (r"\b(?:setx|Set-ExecutionPolicy)\b", "changes system settings"),
    (r"\b(?:ssh|scp|rsync)\s+\S+@", "reaches another machine"),
]
SENSITIVE_PATH = re.compile(r"(?:^|[\\/])(?:\.env(?:\.local)?|\.git[\\/](?:config|hooks)|\.ssh[\\/]|id_(?:rsa|ed25519)|"
                            r"credentials(?:\.json)?|\.npmrc|\.pypirc|secrets?\.(?:json|ya?ml|toml))$", re.I)

# Work that stays in the project and can be undone.
ROUTINE = [
    r"^(?:python|py|python3)(?:\.exe)?\s+-m\s+(?:pytest|unittest|mypy|ruff|black|flake8|pylint|isort|pip\s+(?:install|show|list|freeze)\b)",
    r"^(?:pytest|mypy|ruff|black|flake8|pylint|isort|tox|nox)\b",
    r"^(?:npm|pnpm|yarn)\s+(?:test|run|ci|install|i|add|exec|ls|outdated)\b",
    r"^(?:npx|pnpx)\s+(?:tsc|vitest|jest|eslint|prettier|vite)\b",
    r"^(?:node|deno|bun)\s+\S+\.(?:m?js|ts)\b",
    r"^cargo\s+(?:build|test|check|clippy|fmt|run|tree)\b",
    r"^go\s+(?:build|test|vet|run|mod)\b",
    r"^(?:make|cmake|ninja|gradle|mvn|dotnet\s+(?:build|test|run))\b",
    r"^git\s+(?:status|diff|log|show|add|commit|branch(?!\s+-D)|checkout\s+-b|switch|stash(?:\s+(?:push|list|show|pop|apply))?$|"
    r"fetch|blame|rev-parse|ls-files|grep|worktree\s+(?:add|list))\b",
    r"^pip\s+(?:install|show|list|freeze)\b",
    r"^(?:python|py|python3)(?:\.exe)?\s+[\w./\\-]+\.py\b",
    r"^(?:ls|dir|cat|type|echo|pwd|cd|mkdir|touch|head|tail|wc|find|grep|rg|tree|where|which|Get-ChildItem|Get-Content)\b",
]


@dataclass
class AutoDecision:
    verdict: str          # allow | ask
    reason: str
    by: str               # rules | model | default


def danger_of(tool: str, perm: str, target: str = "", command: str = "") -> str | None:
    """Why an action is dangerous (the person always decides it), or None. Used by the gate's veto in every mode
    but bypass, before any free-folder, "always" or learned allow."""
    cmd = (command or "").strip()
    if target and SENSITIVE_PATH.search(target.replace("\\", "/")):
        return f"touches a sensitive file ({target.replace(chr(92), '/').rsplit('/', 1)[-1]})"
    for pat, why in DANGER:
        if cmd and re.search(pat, cmd, re.I):
            return why
    return None


def classify(tool: str, perm: str, target: str = "", command: str = "") -> AutoDecision | None:
    """The rules' answer, or None when they cannot tell."""
    cmd = (command or "").strip()
    d = danger_of(tool, perm, target, command)
    if d is not None:
        return AutoDecision("ask", d, "rules")
    if perm == "edit":
        return AutoDecision("allow", "an edit inside the allowed folders (it can be undone)", "rules")
    if perm == "network":
        if tool in ("pip_install", "npm_install"):
            return AutoDecision("allow", "an install from the package registry", "rules")
        if cmd.startswith(("http://", "https://")) or tool.startswith(("web_", "browser_", "browse", "http_get")):
            return AutoDecision("allow", "reads the web", "rules")
        return None
    if perm == "run":
        if tool == "run_tests":
            return AutoDecision("allow", "runs the tests", "rules")
        first = re.split(r"\s*(?:&&|\|\||;)\s*", cmd)
        if cmd and all(any(re.match(p, part.strip(), re.I) for p in ROUTINE) for part in first if part.strip()):
            return AutoDecision("allow", "routine project work", "rules")
        return None
    return None


JUDGE_PROMPT = ("You decide whether a coding assistant may take an action without asking its user. Answer ALLOW when the "
                "action stays within the user's project, can be undone, and serves the task; answer ASK when it could "
                "lose data, reach outside the project or the machine, cost money, publish, or you are unsure. "
                "Reply with one word, ALLOW or ASK, then a short reason.")


def model_judge(chat: Callable[[list[dict], int], str]) -> Callable[[str, str, str, str, str], AutoDecision]:
    """A judge backed by a model: chat(messages, max_tokens) -> text."""
    def judge(tool: str, perm: str, target: str, command: str, why: str) -> AutoDecision:
        q = f"Tool: {tool}\nPermission: {perm}\nTarget: {target or '-'}\nCommand: {command or '-'}\nWhy: {why or '-'}"
        try:
            text = (chat([{"role": "system", "content": JUDGE_PROMPT}, {"role": "user", "content": q}], int(AUTO_JUDGE_TOKENS)) or "").strip()
        except Exception as e:
            return AutoDecision("ask", f"the judge could not answer ({str(e)[:80]})", "default")
        m = re.search(r"\b(ALLOW|ASK)\b", text.upper())
        if not m:
            return AutoDecision("ask", "the judge's answer was unclear", "default")
        reason = re.sub(r"^\W*(?:ALLOW|ASK)\W*", "", text, flags=re.I).strip()[:160] or "the model's judgement"
        return AutoDecision(m.group(1).lower(), reason, "model")
    return judge


def decide(tool: str, perm: str, target: str, command: str, why: str,
           judge: Callable[[str, str, str, str, str], AutoDecision] | None = None, learned: "Learned | None" = None) -> AutoDecision:
    d = classify(tool, perm, target, command)
    if d is not None and (d.verdict == "ask" or learned is None):
        return d                                   # danger always reaches the person; nothing learned overrides it
    if learned is not None:
        lv = learned.verdict(tool, command)
        if lv is not None:
            return lv                              # the person's own answers outrank the rules' guesses
    if d is not None:
        return d
    if judge is not None and AUTO_JUDGE:
        return judge(tool, perm, target, command, why)
    return AutoDecision("ask", "the rules cannot classify it and no judge is attached", "default")


AUTO_LEARN_AFTER = setting("HERZIAN_AUTO_LEARN_AFTER", 2, "Times the person must allow a kind of action before auto mode stops asking about it.")


def kind_of(tool: str, command: str) -> str:
    """What counts as 'the same kind of action': the tool and the command's first two words (ffmpeg -i, docker build)."""
    words = [w for w in (command or "").strip().split() if not w.startswith(("'", '"'))][:2]
    return f"{tool}:{' '.join(words)}".lower()


class Learned:
    """What the person's answers taught auto mode, kept on disk: allowed kinds stop asking, a denied kind keeps asking."""

    def __init__(self, path: str | None = None):
        import json
        import os
        import threading
        self.path, self._lock = path, threading.Lock()
        self.data: dict[str, dict] = {}
        if path and os.path.isfile(path):
            try:
                with open(path, encoding="utf-8") as f:
                    self.data = json.load(f)
            except (OSError, ValueError):
                self.data = {}

    def record(self, tool: str, command: str, allowed: bool) -> None:
        import json
        import os
        with self._lock:
            k = kind_of(tool, command)
            row = self.data.setdefault(k, {"allowed": 0, "denied": 0})
            row["allowed" if allowed else "denied"] += 1
            if self.path:
                os.makedirs(os.path.dirname(os.path.abspath(self.path)), exist_ok=True)
                with open(self.path + ".tmp", "w", encoding="utf-8", newline="\n") as f:
                    json.dump(self.data, f, indent=1)
                os.replace(self.path + ".tmp", self.path)

    def verdict(self, tool: str, command: str) -> AutoDecision | None:
        row = self.data.get(kind_of(tool, command))
        if not row:
            return None
        if row["denied"]:
            return AutoDecision("ask", f"you said no to this kind of action before ({kind_of(tool, command)})", "learned")
        if row["allowed"] >= int(AUTO_LEARN_AFTER):
            return AutoDecision("allow", f"you allowed this kind of action {row['allowed']} times", "learned")
        return None
