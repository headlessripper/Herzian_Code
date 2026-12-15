"""Agency: picks and coordinates instruments, handles tool failure and fallbacks,
and respects permission boundaries (spec §4.4).

No instrument output becomes an action without passing through here. Every tool call
is checked against Identity (project constraints), then dispatched through the
ToolBox (which goes through the permission gate). Tool failures are observations:
an instrument that keeps failing is recorded in the SelfModel and, once distrusted,
replaced by its fallback when one exists."""
from __future__ import annotations

from dataclasses import dataclass, field

from ..instruments.cortex import ToolCall
from ..instruments.tools import BY_NAME, Output, ToolBox, tool_ok

# Tools that can stand in for one another when one keeps failing.
FALLBACKS = {
    "run_tests": ["run_pytest_args", "run_command"],
    "grep": ["find_symbol", "find_references"],
    "web_fetch": ["http_get_json"],
    "edit_file": ["write_file"],          # only to create a new file (old == ""): never to overwrite one with a snippet
}


@dataclass
class Agency:
    box: ToolBox
    self_model: object = None              # SelfModel or None
    identity: object = None                # Identity or None
    constraints: list[str] = field(default_factory=list)
    failures: dict = field(default_factory=dict)
    refused: list[dict] = field(default_factory=list)

    def __post_init__(self):
        self.fallbacks = {k: [f for f in v if f in BY_NAME] for k, v in FALLBACKS.items() if k in BY_NAME}

    def act(self, call: ToolCall, done: str | None = None) -> str:
        """Check and dispatch one call. `done`: its output, already fetched (a read run in parallel with others):
        the checks and records still apply, the call is not made again."""
        if self.identity is not None and call.name in BY_NAME and BY_NAME[call.name].target:
            target = str(call.arguments.get(BY_NAME[call.name].target, ""))
            broken = self.identity.violates(call.name, target, self.constraints)
            if broken:
                self.refused.append({"tool": call.name, "target": target, "constraint": broken})
                return f"error: refused: this would break the project constraint \"{broken}\""
        name = call.name
        if done is None and self.self_model is not None and self.self_model.distrusted("tool:" + name):
            for alt in self.fallbacks.get(name, []):
                if alt == "write_file" and not self._creates(call.arguments):
                    continue
                if not self.self_model.distrusted("tool:" + alt) and self.box._ok(alt):
                    if alt not in self.box.loaded:
                        self.box.loaded.append(alt)
                    inner = self.box.dispatch(ToolCall(call.id, alt, self._map(name, alt, call.arguments)))
                    return Output(f"note: {name} has been unreliable; use {alt} instead.\n" + inner, ok=tool_ok(inner),
                                  exit_code=getattr(inner, "exit_code", None))
        out = self.box.dispatch(call) if done is None else done
        # The instrument's own reliability: it answered (a command that ran and exited non-zero still worked)
        ok = not str(out).startswith("error:")
        # a refusal or a missing file is the request's fault, not the tool's
        blameless = any(s in out for s in ("not allowed", "no such file", "missing ", "unknown tool",
                                           "outside", "the person said no", "needs the person"))
        if self.self_model is not None and name in BY_NAME and not blameless:
            self.self_model.record("", "tool:" + name, ok)
        if not tool_ok(out):
            self.failures[name] = self.failures.get(name, 0) + 1
        return out

    def _creates(self, args: dict) -> bool:
        """An edit_file call that only creates a new file (nothing to replace, no file yet)."""
        if str(args.get("old", "")) != "":
            return False
        try:
            return not self.box.ctx.ws.path(str(args.get("path", ""))).exists()
        except Exception:
            return False

    @staticmethod
    def _map(src: str, alt: str, args: dict) -> dict:
        if alt == "write_file" and src == "edit_file":
            return {"path": args.get("path", ""), "content": args.get("new", "")}
        if alt == "run_command":
            return {"command": "python -m pytest -q"}
        if alt in ("find_symbol", "find_references"):
            return {"name": args.get("pattern", "")}
        if alt == "http_get_json":
            return {"url": args.get("url", "")}
        return {k: v for k, v in args.items() if k in BY_NAME[alt].params}

    def choose(self, candidates: list[tuple[str, float]]) -> str:
        """Pick an instrument (cortex, agent) by demonstrated reliability per unit cost.
        candidates: (instrument id, relative cost)."""
        if not candidates:
            raise ValueError("no instruments")
        if self.self_model is None:
            return candidates[0][0]
        return max(candidates, key=lambda c: (self.self_model.reliability(c[0]) / max(c[1], 1e-6)))[0]
