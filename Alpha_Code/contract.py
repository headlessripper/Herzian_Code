"""The cognitive contract: the generic types any environment speaks with Alpha.

Nothing here is software-specific. An environment adapter (software repos first,
MiniGrid as the generality check) maps its world onto these types and puts its own
detail in `payload`. Environments never call organs; they emit and receive these."""
from __future__ import annotations

import itertools
import time
import uuid
from dataclasses import asdict, dataclass, field

_SEQ = itertools.count(1)


def new_id(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S", time.gmtime())


@dataclass
class Criterion:
    """A done-when check: a command whose success means the criterion holds, or a
    statement the person judges."""
    id: str
    label: str
    command: str = ""
    last: str = "unknown"          # pass | fail | unknown


@dataclass
class Objective:
    id: str
    statement: str
    criteria: list[Criterion] = field(default_factory=list)
    constraints: list[str] = field(default_factory=list)
    priority: float = 1.0
    owner: str = "user"
    parent: str | None = None
    environment: str = "software"


@dataclass
class Action:
    id: str
    kind: str                      # tool name, environment action, ask, delegate, ...
    instrument: str                # cortex / tool / agent id that performs it
    arguments: dict = field(default_factory=dict)
    predicted: dict = field(default_factory=dict)       # from WorldModel / Imagination
    permission: str = "read"
    idempotency_key: str = ""
    reversible: bool = True


@dataclass
class Observation:
    source: str                    # instrument | environment | user
    payload: dict
    action_id: str | None = None
    time: str = field(default_factory=now)


@dataclass
class Outcome:
    action_id: str
    observed: dict
    predicted: dict = field(default_factory=dict)
    ground_truth: dict = field(default_factory=dict)    # tests, build, user verdict
    side_effects: list[str] = field(default_factory=list)


@dataclass
class Permission:
    asked: str
    scope: str
    answer: str | None = None      # once | always | deny
    expires: str | None = None


@dataclass
class PlanStep:
    text: str
    status: str = "pending"        # pending | active | done | failed | skipped


@dataclass
class TaskState:
    objective_id: str
    plan: list[PlanStep] = field(default_factory=list)
    current: int = 0
    open_questions: list[str] = field(default_factory=list)
    active_lessons: list[str] = field(default_factory=list)
    journal_seq: int = 0
    status: str = "running"        # running | waiting | done | failed | paused


@dataclass
class Event:
    """The envelope everything travels in."""
    kind: str                      # objective | action | observation | outcome | permission | state | note
    objective_id: str
    body: dict
    seq: int = field(default_factory=lambda: next(_SEQ))
    parent: int | None = None
    time: str = field(default_factory=now)

    def to_dict(self) -> dict:
        return asdict(self)


def to_dict(obj) -> dict:
    return asdict(obj)
