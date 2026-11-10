"""WorldModel: Alpha's model of the environment it works in.

For software it builds a project model from the code itself (which module imports
which, which tests reach which module, which module-level mutable values other
modules read) and uses it to *predict* the consequences of a change before acting:
which files and tests a change to a file can affect, and what hazards it carries.
Every prediction is later compared with what actually happened, so the model's
calibration is measured, not assumed."""
from __future__ import annotations

import ast
import os
from dataclasses import asdict, dataclass, field

from Core.config import setting

from ..instruments.tools import Workspace
from .store import load_json, save_json

PREDICTION_LOG = setting("ALPHA_AC_PREDICTION_LOG", 200, "Past predictions the world model keeps for calibration.")


@dataclass
class Prediction:
    path: str
    files: list[str]
    tests: list[str]                # test files that can be affected
    hazards: list[str]
    confidence: float
    outcome: dict = field(default_factory=dict)


def _module(rel: str) -> str:
    return rel[:-3].replace("/", ".").removesuffix(".__init__")


_MUTABLE = (ast.Dict, ast.List, ast.Set)
# methods that change a dict, list or set in place
_IN_PLACE = {"update", "append", "extend", "insert", "sort", "reverse", "add", "remove", "discard", "pop",
             "clear", "setdefault", "popitem", "intersection_update", "difference_update",
             "symmetric_difference_update"}


def _mutables(tree: ast.Module) -> list[str]:
    """Module-level dict/list/set names, and class attributes holding one (Class.attr)."""
    out = []
    for n in tree.body:
        if isinstance(n, ast.Assign) and isinstance(n.value, _MUTABLE):
            out += [t.id for t in n.targets if isinstance(t, ast.Name)]
        elif isinstance(n, ast.ClassDef):
            for b in n.body:
                if isinstance(b, ast.Assign) and isinstance(b.value, _MUTABLE):
                    out += [f"{n.name}.{t.id}" for t in b.targets if isinstance(t, ast.Name)]
    return out


def _mutating_helpers(tree: ast.Module) -> list[str]:
    """Functions that change one of their own parameters in place (p.update(...), p[k] = v, p += ...)."""
    out = []
    for fn in [n for n in tree.body if isinstance(n, ast.FunctionDef)]:
        params = {a.arg for a in fn.args.args + fn.args.kwonlyargs}
        hit = False
        for n in ast.walk(fn):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in _IN_PLACE \
                    and isinstance(n.func.value, ast.Name) and n.func.value.id in params:
                hit = True
            elif isinstance(n, ast.Assign):
                hit = hit or any(isinstance(t, ast.Subscript) and isinstance(t.value, ast.Name)
                                 and t.value.id in params for t in n.targets)
            elif isinstance(n, ast.AugAssign):
                t = n.target.value if isinstance(n.target, ast.Subscript) else n.target
                hit = hit or (isinstance(t, ast.Name) and t.id in params)
        if hit:
            out.append(fn.name)
    return out


def mechanisms(ws: Workspace) -> set[str]:
    """The mechanisms a repo's code exposes, as Plasticity's retrieval cues: a shared
    mutable value other modules read, and a helper that changes its argument in place."""
    w = WorldModel().build(ws)
    found = set()
    for src, names in w.mutables.items():
        if names and any(src != f and src in deps for f, deps in w.imports.items()):
            found.add("shared-mutable-state")
    for f in w.imports:
        if f.split("/")[-1].startswith("test_"):
            continue
        try:
            tree = ast.parse((ws.root / f).read_text(encoding="utf-8", errors="replace"))
        except SyntaxError:
            continue
        if _mutating_helpers(tree):
            found.add("mutating-helper")
    return found


class WorldModel:
    def __init__(self, path: str | None = None):
        self.path = path
        self.imports: dict[str, set[str]] = {}      # file -> files it imports
        self.mutables: dict[str, list[str]] = {}    # file -> module-level dict/list/set names
        self.uses: dict[str, set[str]] = {}         # file -> names it imports from others
        self.tools: dict[str, str] = {}             # instruments available and what they do
        self.log: list[dict] = load_json(path, []) if path else []

    # ---- building the model ----------------------------------------------------------------
    def build(self, ws: Workspace) -> "WorldModel":
        files = [f for f in ws.list_files() if f.endswith(".py")]
        mods = {_module(f): f for f in files}
        self.imports, self.mutables, self.uses = {}, {}, {}
        for f in files:
            try:
                tree = ast.parse((ws.root / f).read_text(encoding="utf-8", errors="replace"))
            except SyntaxError:
                continue
            deps, names = set(), set()
            pkg = _module(f).rsplit(".", 1)[0] if "." in _module(f) else ""
            for n in ast.walk(tree):
                if isinstance(n, ast.Import):
                    for a in n.names:
                        if a.name in mods:
                            deps.add(mods[a.name])
                elif isinstance(n, ast.ImportFrom):
                    base = n.module or ""
                    if n.level:
                        parts = pkg.split(".") if pkg else []
                        parts = parts[: len(parts) - (n.level - 1)] if n.level > 1 else parts
                        base = ".".join([p for p in parts if p] + ([base] if base else []))
                    if base in mods:
                        deps.add(mods[base])
                    for a in n.names:
                        full = f"{base}.{a.name}" if base else a.name
                        if full in mods:
                            deps.add(mods[full])
                        names.add(a.name)
            self.imports[f] = deps
            self.uses[f] = names
            self.mutables[f] = _mutables(tree)
        return self

    def dependents(self, path: str) -> set[str]:
        """Every file that imports `path`, directly or through others."""
        out, frontier = set(), {path}
        while frontier:
            nxt = {f for f, deps in self.imports.items() if deps & frontier and f not in out}
            out |= nxt
            frontier = nxt
        return out

    # ---- predicting -------------------------------------------------------------------------
    def predict(self, path: str) -> Prediction:
        deps = self.dependents(path)
        tests = sorted(f for f in deps | {path} if os.path.basename(f).startswith("test_"))
        files = sorted(f for f in deps if not os.path.basename(f).startswith("test_"))
        hazards = []
        for src, names in self.mutables.items():
            roots = {n.split(".")[0] for n in names}            # Roles.viewer is read through Roles
            readers = sorted(f for f in self.imports if src in self.imports[f] and roots & self.uses.get(f, set()))
            if names and (src == path or src in self.imports.get(path, set())) and readers:
                hazards.append(f"{', '.join(names)} in {src} is a shared mutable value read by "
                               f"{', '.join(readers)}; changing it in place changes it for every reader. "
                               f"Copy it before modifying.")
        return Prediction(path, files, tests, hazards, self.calibration())

    def record(self, pred: Prediction, broken_tests: list[str]) -> dict:
        """Compare a prediction with what broke. A broken test whose file was not
        predicted is a miss."""
        broken_files = sorted({t.split("::")[0] for t in broken_tests})
        missed = [f for f in broken_files if f not in pred.tests]
        result = {"path": pred.path, "predicted": pred.tests, "broken": broken_files, "missed": missed,
                  "hit": not missed}
        self.log = (self.log + [result])[-PREDICTION_LOG:]
        if self.path:
            save_json(self.path, self.log)
        return result

    def calibration(self) -> float:
        """Share of past predictions that caught every test that broke (0.5 with no history)."""
        if not self.log:
            return 0.5
        return sum(1 for r in self.log if r.get("hit")) / len(self.log)

    def summary(self) -> str:
        return "\n".join(f"{f} imports {', '.join(sorted(d))}" for f, d in self.imports.items() if d) or "(no imports)"

    def to_dict(self) -> dict:
        return {"imports": {k: sorted(v) for k, v in self.imports.items()}, "mutables": self.mutables,
                "calibration": self.calibration(), "predictions": len(self.log)}


def prediction_dict(p: Prediction) -> dict:
    return asdict(p)
