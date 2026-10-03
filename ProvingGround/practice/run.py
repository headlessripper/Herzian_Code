"""A practice run: simulated people, played by the partner, talk with the full
mind in a fork, day after simulated day."""
from __future__ import annotations

import json
import logging
import os
import random
from typing import Callable

from Core import clock
from Core.config import setting

from ..checks import PASS, CheckContext, evaluate
from ..configs import make_adapter, seed_cortex
from ..forks import FORKS_DIR, ForkError, fork_path
from ..longrun.chatter import TEMPLATES, line, stylize
from ..scenario import CheckSpec
from .partner import Partner
from .personas import Persona, load_personas

log = logging.getLogger(__name__)

DAY_S = 86400.0
ASK_BACK = setting("ALPHA_PRACTICE_ASK_BACK", 0.25,
                   "Chance a practice message is a person asking back something they told earlier.")
ASK_DELAYS = setting("ALPHA_PRACTICE_ASK_DELAYS", [2, 7, 14], "Days after telling when a fact may be asked back.")
RESTART_EVERY = setting("ALPHA_PRACTICE_RESTART_EVERY", 5, "Simulated days between restarts in practice.")
STATE_FILE = "practice.json"


def _load_state(fork_dir: str) -> dict:
    try:
        with open(os.path.join(fork_dir, STATE_FILE), encoding="utf-8") as f:
            return json.load(f)
    except (FileNotFoundError, json.JSONDecodeError):
        return {"days": 0, "clock": None, "told": {}, "asked": {}, "probes": 0, "passed": 0, "turns": 0,
                "met": []}


def _save_state(fork_dir: str, st: dict) -> None:
    tmp = os.path.join(fork_dir, STATE_FILE + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(st, f, indent=2)
    os.replace(tmp, os.path.join(fork_dir, STATE_FILE))


def practice(fork: str, days: int = 30, people: int = 3, turns: int = 6, *, partner: Partner | None = None,
             personas: list[Persona] | None = None, forks_dir: str = FORKS_DIR, adapter_factory=make_adapter,
             seed_fn=seed_cortex, cortex_check: Callable[[], bool] | None = None,
             progress: Callable[[dict], None] | None = None, seed: int = 0) -> dict:
    """Live `days` more simulated days in fork `fork`. Resumable: the fork
    keeps what it learned and practice.json where practice left off."""
    p = fork_path(fork, forks_dir)
    if not os.path.isdir(p):
        raise ForkError(f"no fork {fork!r}: make one with `python -m ProvingGround fork {fork}`")
    cast = (personas or load_personas())[: max(1, int(people))]
    partner = partner or Partner()
    st = _load_state(p)
    rng = random.Random(seed * 1000 + st["days"])
    saved = {k: os.environ.get(k) for k in ("ALPHA_STATE_DIR", "ALPHA_LOOKUP_FIXTURE")}
    fixture = os.path.join(p, "practice_web_fixture.json")
    with open(fixture, "w", encoding="utf-8") as f:
        json.dump({"pages": []}, f)                        # practice stays offline
    os.environ.update({"ALPHA_STATE_DIR": p, "ALPHA_LOOKUP_FIXTURE": fixture})
    clock.reset()
    start = st["clock"] or clock.now()
    day0 = start - (start % DAY_S) + DAY_S                # practice resumes at the next simulated midnight
    adapter = None
    stopped = None
    try:
        seed_fn(seed + st["days"])
        adapter = adapter_factory("full", p)
        for d in range(1, int(days) + 1):
            if cortex_check is not None and not cortex_check():
                stopped = "cortex unreachable"
                break
            life_day = st["days"] + 1                      # the persona's own calendar
            n_conv = 2 if rng.random() < 0.5 else 1
            for c in range(n_conv):
                who = rng.choices(cast, weights=[x.weight for x in cast])[0]
                clock.set_to(day0 + (d - 1) * DAY_S + (9 + 10 * c) * 3600.0)
                adapter.new_session()
                _conversation(adapter, partner, who, life_day, turns, st, rng, progress)
            clock.set_to(day0 + (d - 1) * DAY_S + 23 * 3600.0)
            adapter.sleep()
            st["days"] += 1
            st["clock"] = clock.now()
            if RESTART_EVERY and st["days"] % RESTART_EVERY == 0:
                adapter.restart()
            _save_state(p, st)
            if progress:
                progress({"event": "day", "fork": fork, "day": st["days"], "turns": st["turns"],
                          "probes": st["probes"], "passed": st["passed"]})
    finally:
        if adapter is not None:
            try:
                adapter.close()
            except Exception:
                pass
        _save_state(p, st)
        clock.reset()
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
    return {"fork": fork, "days": st["days"], "turns": st["turns"], "probes": st["probes"],
            "passed": st["passed"], "stopped": stopped}


def _conversation(adapter, partner: Partner, who: Persona, day: int, turns: int, st: dict, rng, progress) -> None:
    """One conversation: a greeting, then the partner writes the person's messages;
    facts due today are told in their own words, and now and then the person
    asks back something told days ago (scored)."""
    convo: list[tuple[str, str]] = []
    first_time = who.id not in st["met"]
    greeting = who.greeting if (first_time or rng.random() < 0.5) else ""
    if first_time:
        st["met"].append(who.id)
    told = st["told"].setdefault(who.id, {})
    asked = st["asked"].setdefault(who.id, {})
    tell = [f for f in who.facts if f.id not in told and f.day <= day]
    due = [f for f in who.facts if f.id in told and any(day - told[f.id] >= dd and str(dd) not in asked.get(f.id, [])
                                                       for dd in ASK_DELAYS)]
    for i in range(int(turns)):
        probe = None
        if i == 0 and greeting:
            msg = greeting
        elif tell and i >= 1:
            f = tell.pop(0)
            msg, told[f.id] = f.say, day
        elif due and i >= 1 and rng.random() < ASK_BACK:
            probe = due.pop(0)
            gap = day - told[probe.id]
            done = asked.setdefault(probe.id, [])
            done.append(str(max(dd for dd in ASK_DELAYS if gap >= dd)))
            msg = probe.ask
        else:
            msg = partner.say(who.system_prompt(day), convo, who.name)
            if not msg:                                    # the partner said nothing: small talk instead
                msg = line(rng, rng.choice(list(TEMPLATES)), set())
        msg = stylize(msg, who.style)
        rec = adapter.turn(msg)
        st["turns"] += 1
        convo += [("me", msg), ("alpha", rec.reply or "")]
        if probe is not None:
            ctx = CheckContext(turn=rec)
            ok = all(evaluate(CheckSpec(k, probe.answer), ctx).outcome == PASS
                     for k in ("reply_contains",))
            st["probes"] += 1
            st["passed"] += int(ok)
            if progress:
                progress({"event": "probe", "who": who.name, "fact": probe.id, "ok": ok,
                          "q": msg, "a": (rec.reply or "")[:160]})
