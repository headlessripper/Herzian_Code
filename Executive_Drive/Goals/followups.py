"""Follow-ups: what Alpha means to ask someone later (Phase 15-E).

Prospective memory, the intention to act at a future moment (Einstein &
McDaniel, 1990): someone mentions something still pending (an exam on
Friday, waiting for results), and Alpha keeps the intention to ask how it went
once it is due, in the next fitting conversation with that person. The organ
decides which intention and when; the cortex only phrases it. One store per
person, so one person's follow-ups never reach another."""
from __future__ import annotations

import json
import logging
import os

from Core import clock
from Core.config import setting

log = logging.getLogger("alpha.cognition")

MIN_DELAY_S = setting("ALPHA_FOLLOWUP_MIN_DELAY_S", 21600.0, "Shortest wait before a follow-up is due (6 h).")
MAX_RAISES = setting("ALPHA_FOLLOWUP_MAX_RAISES", 2, "Times a follow-up is raised without an answer before it is dropped.")
ANSWER_SIM = setting("ALPHA_FOLLOWUP_ANSWER_SIM", 0.45,
                     "Similarity of a message to a follow-up's subject that counts as an answer.")
RAISE_GAP_S = setting("ALPHA_FOLLOWUP_RAISE_GAP_S", 72000.0,
                      "Least time between two raisings of the same follow-up (no asking twice a day).")
MAX_OPEN = setting("ALPHA_FOLLOWUP_MAX_OPEN", 20, "Most open follow-ups kept per person.")


class FollowUps:
    def __init__(self, path: str | None = None):
        self.path = path
        self.items: list[dict] = []   # {id, about, ask, due, created, status, raised, raised_in}

    def add(self, about: str, ask: str, after_days: float, now: float | None = None) -> dict | None:
        about, ask = (about or "").strip()[:120], (ask or "").strip()[:200]
        if not about or not ask:
            return None
        now = clock.now() if now is None else now
        for it in self.items:                       # the same thing again: refresh, not duplicate
            if it["status"] == "open" and it["about"].lower() == about.lower():
                return it
        over = now + max(MIN_DELAY_S, float(after_days or 0) * 86400.0)
        due = over - (over % 86400.0) + 86400.0       # the day after it is over (not the morning of it)
        it = {"id": 1 + max([i["id"] for i in self.items] or [0]), "about": about, "ask": ask,
              "due": due, "created": now,
              "status": "open", "raised": 0, "raised_in": ""}
        self.items.append(it)
        opened = [i for i in self.items if i["status"] == "open"]
        if len(opened) > MAX_OPEN:
            opened[0]["status"] = "dropped"
        self.save()
        return it

    def open(self) -> list[dict]:
        return [i for i in self.items if i["status"] == "open"]

    def pick(self, session: str, now: float | None = None) -> dict | None:
        """The one to raise in this conversation: due, not yet raised here, oldest first."""
        now = clock.now() if now is None else now
        if any(i["raised_in"] == session for i in self.open()):
            return None                              # one per conversation
        due = [i for i in self.open() if i["due"] <= now and now - i.get("raised_at", 0.0) >= RAISE_GAP_S]
        return min(due, key=lambda i: i["due"]) if due else None

    def raised(self, it: dict, session: str, now: float | None = None) -> None:
        it["raised"] += 1
        it["raised_in"] = session
        it["raised_at"] = clock.now() if now is None else now
        self.save()

    def settle(self, similarity, session: str) -> list[dict]:
        """Close follow-ups the person's message answers (similarity(about) >=
        ANSWER_SIM), and drop those raised too often without an answer in an
        earlier conversation. Returns those answered."""
        done = []
        for it in self.open():
            try:
                s = float(similarity(it["about"] + " " + it["ask"]))
            except Exception:
                s = 0.0
            if s >= ANSWER_SIM and (it["raised"] or clock.now() >= it["due"]):
                it["status"] = "done"
                done.append(it)
            elif it["raised"] >= MAX_RAISES and it["raised_in"] != session \
                    and clock.now() - it.get("raised_at", 0.0) >= RAISE_GAP_S:
                it["status"] = "dropped"
        if done:
            self.save()
        return done

    def save(self) -> None:
        if not self.path:
            return
        try:
            tmp = self.path + ".tmp"
            with open(tmp, "w", encoding="utf-8") as f:
                json.dump({"items": self.items[-200:]}, f, indent=2)
            os.replace(tmp, self.path)
        except Exception as e:
            log.error("follow-ups save failed: %s", e)

    @classmethod
    def load(cls, path: str) -> "FollowUps":
        fu = cls(path)
        try:
            with open(path, encoding="utf-8") as f:
                fu.items = [i for i in json.load(f).get("items", []) if isinstance(i, dict) and i.get("about")]
        except FileNotFoundError:
            pass
        except Exception as e:
            log.error("follow-ups load failed: %s", e)
        return fu
