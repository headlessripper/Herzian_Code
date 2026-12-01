"""One durable list of everything that runs: jobs, agents and subagents, background commands,
model downloads. Each registers when it starts and updates as it goes, so the Tasks pane shows
work whoever started it, and the list survives a restart (spec §3.8)."""
from __future__ import annotations

import threading
import time

from Core.config import setting

from ..organs.store import load_json, save_json

TASKS_KEPT = setting("ALPHA_AC_TASKS_KEPT", 200, "Finished tasks the task list keeps (oldest drop first).")

LIVE = ("running", "waiting")


class TaskRegistry:
    def __init__(self, path: str, changed=None):
        self.path = path
        self.changed = changed or (lambda: None)
        self._lock = threading.RLock()
        self.items: dict[str, dict] = {t["id"]: t for t in load_json(path, []) if isinstance(t, dict) and "id" in t}
        dirty = False
        for t in self.items.values():                 # whatever was running when the app stopped did not finish
            if t.get("status") in LIVE:
                t.update(status="stopped", ended=t.get("updated") or time.time(),
                         detail=(t.get("detail") or "") + " (interrupted: the app stopped)")
                dirty = True
        if dirty:
            self._save()

    def _save(self) -> None:
        live = [t for t in self.items.values() if t.get("status") in LIVE]
        done = sorted((t for t in self.items.values() if t.get("status") not in LIVE),
                      key=lambda t: t.get("ended") or t.get("updated") or 0)[-int(TASKS_KEPT):]
        self.items = {t["id"]: t for t in live + done}
        save_json(self.path, list(self.items.values()))

    def upsert(self, tid: str, *, notify: bool = True, **fields) -> dict:
        """Create or update a task. Fields follow the Tasks contract: kind, title, sessionId, status,
        detail, tail, parent."""
        with self._lock:
            now = time.time()
            t = self.items.get(tid) or {"id": tid, "started": now, "kind": "task", "title": tid, "status": "running"}
            before = (t.get("status"), t.get("detail"))
            t.update({k: v for k, v in fields.items() if v is not None})
            t["updated"] = now
            if t.get("status") not in LIVE:
                t.setdefault("ended", now)
            else:
                t.pop("ended", None)
            self.items[tid] = t
            if notify or before != (t.get("status"), t.get("detail")):
                self._save()
                self.changed()
            return dict(t)

    def finish(self, tid: str, status: str = "done", detail: str | None = None) -> dict | None:
        with self._lock:
            if tid not in self.items:
                return None
            return self.upsert(tid, status=status, detail=detail, ended=time.time())

    def list(self, sid: str | None = None) -> list[dict]:
        with self._lock:
            out = [{"detail": "", "tail": [], "keepAwake": False, "sessionId": "", **t}
                   for t in self.items.values() if not sid or t.get("sessionId") == sid]
        return sorted(out, key=lambda t: (t.get("status") not in LIVE, -(t.get("started") or 0)))
