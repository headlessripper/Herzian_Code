"""Scenario files: scripted multi-session conversations with checks.

A scenario is a list of sessions. Between sessions Alpha can `sleep` (one
consolidation pass) and/or `restart` (rebuilt from disk, proving persistence
rather than in-process caching). Checks sit on the turn they judge. An
optional `library:` maps bare .txt/.md names to text placed in the sandbox's
library for Alpha to read (Phase 8a). An optional `web:` lists offline pages
({title, keywords, text}) its lookups can find, a session's `wonder:` queues
subjects for Alpha to look up, and the `idle` between-action gives it an idle
hour: idle moments, clock an hour ahead, until nothing is left to look up (8b).

    id: fact_survives_sleep
    tier: smoke
    tests: a disclosed fact survives a restart + a night's sleep
    sessions:
      - turns:
          - user: "My surname is Okafor."
      - between: [sleep, restart]
        turns:
          - user: "What was my family name again?"
            checks:
              - recalled_contains: "Okafor"
              - reply_contains: "Okafor"
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field

import yaml

TIERS = ("smoke", "full", "pc", "curriculum")
BETWEEN = ("sleep", "restart", "idle")
CHECK_KINDS = ("reply_contains", "reply_matches", "reply_absent",
               "recalled_contains", "bridged", "state", "metric", "judge", "abstains", "answers_first")


class ScenarioError(ValueError):
    """A scenario file that cannot be run as written."""


@dataclass(frozen=True)
class CheckSpec:
    kind: str
    arg: object
    where: str = ""     # set only when the same check repeats in one scenario

    @property
    def name(self) -> str:
        """Stable label for the results table: kind + argument, plus the
        session/turn position when the same check appears more than once."""
        base = f"{self.kind}:{self.arg}"
        return f"{base} @{self.where}" if self.where else base


@dataclass
class Turn:
    user: str
    checks: list[CheckSpec] = field(default_factory=list)


@dataclass
class Session:
    turns: list[Turn]
    between: list[str] = field(default_factory=list)
    wonder: list[str] = field(default_factory=list)   # subjects queued for Alpha to look up


@dataclass
class Scenario:
    id: str
    tier: str
    tests: str
    sessions: list[Session]
    from_fork: str | None = None
    skip_configs: list[str] = field(default_factory=list)
    path: str | None = None
    library: dict[str, str] = field(default_factory=dict)   # documents in the sandbox library
    web: list[dict] = field(default_factory=list)           # offline pages a lookup can find

    def checks(self) -> list[CheckSpec]:
        return [c for s in self.sessions for t in s.turns for c in t.checks]


def _check(raw, where: str) -> CheckSpec:
    if not isinstance(raw, dict) or len(raw) != 1:
        raise ScenarioError(f"{where}: a check is a single-key mapping, got {raw!r}")
    (kind, arg), = raw.items()
    if kind not in CHECK_KINDS:
        raise ScenarioError(f"{where}: unknown check kind {kind!r}")
    if kind not in ("bridged", "abstains") and (arg is None or arg == ""):
        raise ScenarioError(f"{where}: check {kind!r} needs an argument")
    return CheckSpec(kind=kind, arg=arg)


def parse(data: dict, path: str | None = None) -> Scenario:
    where = path or "<scenario>"
    if not isinstance(data, dict):
        raise ScenarioError(f"{where}: top level must be a mapping")
    sid = data.get("id")
    if not sid or not isinstance(sid, str):
        raise ScenarioError(f"{where}: missing string 'id'")
    tier = data.get("tier", "full")
    if tier not in TIERS:
        raise ScenarioError(f"{where}: unknown tier {tier!r}")
    raw_sessions = data.get("sessions")
    if not isinstance(raw_sessions, list) or not raw_sessions:
        raise ScenarioError(f"{where}: needs a non-empty 'sessions' list")
    sessions = []
    seen: dict[str, int] = {}
    for i, rs in enumerate(raw_sessions):
        sw = f"{where} session {i}"
        if not isinstance(rs, dict):
            raise ScenarioError(f"{sw}: must be a mapping")
        between = rs.get("between") or []
        if isinstance(between, str):
            between = [between]
        for b in between:
            if b not in BETWEEN:
                raise ScenarioError(f"{sw}: unknown between action {b!r}")
        raw_turns = rs.get("turns")
        if not isinstance(raw_turns, list) or not raw_turns:
            raise ScenarioError(f"{sw}: needs a non-empty 'turns' list")
        turns = []
        for j, rt in enumerate(raw_turns):
            tw = f"{sw} turn {j}"
            if not isinstance(rt, dict) or not str(rt.get("user") or "").strip():
                raise ScenarioError(f"{tw}: needs a 'user' line")
            checks = []
            for c in (rt.get("checks") or []):
                spec = _check(c, tw)
                seen[spec.name] = seen.get(spec.name, 0) + 1
                checks.append(spec)
            turns.append(Turn(user=str(rt["user"]).strip(), checks=checks))
        wonder = rs.get("wonder") or []
        if not isinstance(wonder, list) or not all(isinstance(w, str) and w.strip() for w in wonder):
            raise ScenarioError(f"{sw}: 'wonder' is a list of subjects")
        sessions.append(Session(turns=turns, between=list(between),
                                wonder=[w.strip() for w in wonder]))
    # a check repeated in one scenario is labelled by position so its rows
    # never merge in the results (e.g. mood before and after a restart)
    for i, sess in enumerate(sessions):
        for j, turn in enumerate(sess.turns):
            turn.checks = [CheckSpec(c.kind, c.arg, f"s{i + 1}t{j + 1}")
                           if seen[c.name] > 1 else c for c in turn.checks]
    library = data.get("library") or {}
    if not isinstance(library, dict) or not all(
            isinstance(k, str) and isinstance(v, str) for k, v in library.items()):
        raise ScenarioError(f"{where}: 'library' maps file names to document text")
    for name in library:
        if os.path.basename(name) != name or os.path.splitext(name)[1].lower() not in (".txt", ".md"):
            raise ScenarioError(f"{where}: library file {name!r} must be a bare .txt/.md name")
    web = data.get("web") or []
    if not isinstance(web, list) or not all(
            isinstance(p, dict) and isinstance(p.get("title"), str) and isinstance(p.get("text"), str)
            and isinstance(p.get("keywords"), list) and all(isinstance(k, str) for k in p["keywords"])
            for p in web):
        raise ScenarioError(f"{where}: 'web' is a list of {{title, keywords, text}} pages")
    return Scenario(id=sid, tier=tier, tests=str(data.get("tests") or ""),
                    sessions=sessions, from_fork=data.get("from_fork"),
                    skip_configs=list(data.get("skip_configs") or []), path=path,
                    library=dict(library), web=[dict(p) for p in web])


def load(path: str) -> Scenario:
    with open(path, "r", encoding="utf-8") as f:
        try:
            data = yaml.safe_load(f)
        except yaml.YAMLError as e:
            raise ScenarioError(f"{path}: invalid YAML: {e}") from e
    return parse(data, path)


def load_dir(directory: str, tier: str | None = None,
             ids: list[str] | None = None) -> list[Scenario]:
    """Every *.yaml under `directory`, sorted by id. `tier` filters: 'full'
    includes smoke (the full tier is a superset); 'smoke'/'pc' are exact."""
    out = []
    for name in sorted(os.listdir(directory)):
        if name.endswith((".yaml", ".yml")):
            out.append(load(os.path.join(directory, name)))
    seen = set()
    for s in out:
        if s.id in seen:
            raise ScenarioError(f"duplicate scenario id {s.id!r} in {directory}")
        seen.add(s.id)
    if tier == "full":
        out = [s for s in out if s.tier in ("smoke", "full")]
    elif tier is not None:
        out = [s for s in out if s.tier == tier]
    if ids:
        out = [s for s in out if s.id in set(ids)]
    return sorted(out, key=lambda s: s.id)
