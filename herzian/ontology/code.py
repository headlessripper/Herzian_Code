"""Filling the ontology from code, deterministically: Python modules, classes, functions, methods,
tests, imports, calls and inheritance, read with `ast`. Incremental: a file is re-read only when its
content hash changed, and its old symbols are dropped first.

Names: a module is its repo-relative path ("pkg/mod.py"); a symbol is "pkg/mod.py::Name" or
"pkg/mod.py::Class.method"; an external package is its top-level import name.
"""
from __future__ import annotations

import ast
import hashlib
import os

from .store import Ontology, OntologyError

SKIP = {".git", ".venv", "venv", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache", "dist", "build",
        ".worktrees", "site-packages", ".tox"}
MAX_FILE_BYTES = 400_000


def _is_test_file(rel: str) -> bool:
    b = os.path.basename(rel)
    return b.startswith("test_") or b.endswith("_test.py")


def _module_files(root: str) -> list[str]:
    out = []
    for dp, dns, fns in os.walk(root):
        dns[:] = [d for d in dns if d not in SKIP and not d.startswith(".")]
        for f in fns:
            if f.endswith(".py"):
                out.append(os.path.relpath(os.path.join(dp, f), root).replace(os.sep, "/"))
    return sorted(out)


def _resolve(mod: str, rel_from: str, level: int, files: set[str]) -> str | None:
    """A dotted import -> the repo file it names, if it is in the repo."""
    base = os.path.dirname(rel_from).split("/") if level else []
    if level:
        base = base[:len(base) - (level - 1)] if level > 1 else base
    parts = [p for p in base if p] + ([p for p in mod.split(".") if p] if mod else [])
    for cand in ("/".join(parts) + ".py", "/".join(parts + ["__init__.py"])):
        if cand in files:
            return cand
    return None


def _sig(node) -> str:
    if isinstance(node, ast.ClassDef):
        return "class(" + ", ".join(ast.unparse(b) for b in node.bases)[:120] + ")"
    a = node.args
    names = [x.arg for x in a.posonlyargs + a.args if x.arg not in ("self", "cls")]
    if a.vararg:
        names.append("*" + a.vararg.arg)
    names += [x.arg for x in a.kwonlyargs]
    if a.kwarg:
        names.append("**" + a.kwarg.arg)
    return "(" + ", ".join(names)[:160] + ")"


def _doc(node) -> str:
    d = ast.get_docstring(node) or ""
    return d.strip().splitlines()[0][:200] if d.strip() else ""


class CodeIndexer:
    def __init__(self, onto: Ontology):
        self.o = onto

    def index(self, root: str, project: str) -> dict:
        """Index (or refresh) every Python file under root. Returns counts."""
        root = os.path.abspath(root)
        files = _module_files(root)
        fileset = set(files)
        self.o.add(project, "software.Repository", project, {"root": root}, "code")
        seen_hash: dict[str, str] = {}
        changed = []
        for rel in files:
            p = os.path.join(root, rel)
            try:
                if os.path.getsize(p) > MAX_FILE_BYTES:
                    continue
                data = open(p, "rb").read()
            except OSError:
                continue
            h = hashlib.sha1(data).hexdigest()
            seen_hash[rel] = h
            old = self.o.get(rel, project)
            if old is not None and old.attrs.get("hash") == h:
                continue
            changed.append((rel, data))
        # files that vanished
        for e in self.o.of_type("software.Module", project):
            if e.name not in seen_hash:
                self.o.remove_where(project, "file", e.name)
                self.o.remove(e.name, project)
        for rel, data in changed:
            self.o.remove_where(project, "file", rel)
            self._module(rel, data, project, seen_hash[rel])
        # Relations into a re-read file were dropped with its old symbols, so links are rebuilt for
        # every file whenever anything changed (parsing is cheap next to embedding or a model call).
        pending_links = []
        if changed:
            for rel in files:
                try:
                    data = open(os.path.join(root, rel), "rb").read()
                except OSError:
                    continue
                if len(data) <= MAX_FILE_BYTES:
                    pending_links += self._links(rel, data, project, fileset)
        for src, rel_, dst in pending_links:
            try:
                self.o.relate(src, rel_, dst, project, source="code")
            except OntologyError:
                pass
        self.o.commit()
        return {"files": len(files), "reindexed": len(changed), **self.o.stats(project)}

    # ---- pass 1: entities -----------------------------------------------------------------------
    def _module(self, rel: str, data: bytes, project: str, h: str) -> None:
        typ = "software.TestFile" if _is_test_file(rel) else "software.Module"
        self.o.add(rel, typ, project, {"file": rel, "hash": h}, "code")
        pkg = os.path.dirname(rel)
        if pkg:
            self.o.add(pkg, "software.Package", project, {}, "code")
            try:
                self.o.relate(rel, "part_of", pkg, project, source="code")
            except OntologyError:
                pass
        try:
            tree = ast.parse(data.decode("utf-8", errors="replace"))
        except SyntaxError:
            return
        for node in tree.body:
            if isinstance(node, ast.ClassDef):
                cname = f"{rel}::{node.name}"
                self.o.add(cname, "software.Class", project, {"file": rel, "line": node.lineno, "sig": _sig(node),
                                                              "doc": _doc(node)}, "code")
                self.o.relate(rel, "defines", cname, project, source="code")
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        mname = f"{cname}.{sub.name}"
                        t = "software.Test" if typ == "software.TestFile" and sub.name.startswith("test") else "software.Method"
                        self.o.add(mname, t, project, {"file": rel, "line": sub.lineno, "sig": _sig(sub), "doc": _doc(sub)}, "code")
                        self.o.relate(rel, "defines", mname, project, source="code")
                        if t == "software.Method":
                            self.o.relate(mname, "member_of", cname, project, source="code")
            elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                fname = f"{rel}::{node.name}"
                t = "software.Test" if typ == "software.TestFile" and node.name.startswith("test") else "software.Function"
                self.o.add(fname, t, project, {"file": rel, "line": node.lineno, "sig": _sig(node), "doc": _doc(node)}, "code")
                self.o.relate(rel, "defines", fname, project, source="code")

    # ---- pass 2: relations between entities (after every module of the batch exists) -------------
    def _links(self, rel: str, data: bytes, project: str, files: set[str]) -> list[tuple[str, str, str]]:
        try:
            tree = ast.parse(data.decode("utf-8", errors="replace"))
        except SyntaxError:
            return []
        out: list[tuple[str, str, str]] = []
        names: dict[str, str] = {}          # local name -> entity name it refers to
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for a in node.names:
                    tgt = _resolve(a.name, rel, 0, files)
                    out += self._import(rel, tgt, a.name, project)
                    if tgt:
                        names[(a.asname or a.name).split(".")[0]] = tgt
            elif isinstance(node, ast.ImportFrom):
                tgt = _resolve(node.module or "", rel, node.level or 0, files)
                out += self._import(rel, tgt, node.module or "", project)
                for a in node.names:
                    sub = _resolve(((node.module + ".") if node.module else "") + a.name, rel, node.level or 0, files)
                    if sub:
                        out += self._import(rel, sub, "", project)
                        names[a.asname or a.name] = sub
                    elif tgt:
                        names[a.asname or a.name] = f"{tgt}::{a.name}"
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                names.setdefault(node.name, f"{rel}::{node.name}")
            elif isinstance(node, ast.ClassDef):
                names.setdefault(node.name, f"{rel}::{node.name}")
        test_file = _is_test_file(rel)

        def calls_in(fn_node, fn_name):
            for n in ast.walk(fn_node):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id in names:
                    tgt = names[n.func.id]
                    if "::" in tgt and tgt != fn_name:
                        out.append((fn_name, "calls", tgt))
                        if test_file:
                            out.append((rel, "tests", tgt))
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                calls_in(node, f"{rel}::{node.name}")
            elif isinstance(node, ast.ClassDef):
                for b in node.bases:
                    if isinstance(b, ast.Name) and b.id in names and "::" in names[b.id]:
                        out.append((f"{rel}::{node.name}", "inherits", names[b.id]))
                for sub in node.body:
                    if isinstance(sub, (ast.FunctionDef, ast.AsyncFunctionDef)):
                        calls_in(sub, f"{rel}::{node.name}.{sub.name}")
        return out

    def _import(self, rel: str, tgt: str | None, dotted: str, project: str) -> list[tuple[str, str, str]]:
        if tgt:
            out = [(rel, "imports", tgt), (rel, "depends_on", tgt)]
            if _is_test_file(rel) and not _is_test_file(tgt):
                out.append((rel, "tests", tgt))
            return out
        top = (dotted or "").split(".")[0]
        if not top:
            return []
        if self.o.get(top, project) is None:
            self.o.add(top, "software.Dependency", project, {}, "code")
        return [(rel, "imports", top), (rel, "depends_on", top)]
