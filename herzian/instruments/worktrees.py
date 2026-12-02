"""Isolated workspaces for agents that edit (spec §3.10): each gets a git worktree made from the lead's
current files (committed or not), works there, and its change comes back as a patch applied with a
three-way merge. A conflict leaves the lead's files untouched and keeps the agent's patch for review.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import tempfile

from Core.config import setting

AGENT_WORKTREES = setting("HERZIAN_AGENT_WORKTREES", True, "Agents that edit work in their own git worktree and merge back.")
GIT_TIMEOUT_S = setting("HERZIAN_GIT_TIMEOUT_S", 60.0, "Seconds one git command for an agent worktree may take.")


def _git(cwd: str, *args: str, check: bool = True, input: str | None = None) -> str:
    # Bytes, not text: Windows text pipes would turn a patch's LF into CRLF and it would no longer apply.
    r = subprocess.run(["git", "-c", "core.autocrlf=false", *args], cwd=cwd, capture_output=True,
                       timeout=float(GIT_TIMEOUT_S), input=input.encode("utf-8") if input is not None else None)
    out, err = r.stdout.decode("utf-8", "replace"), r.stderr.decode("utf-8", "replace")
    if check and r.returncode != 0:
        raise RuntimeError(f"git {' '.join(args[:2])}: {(err or out).strip()[:300]}")
    return out


def is_repo(root: str) -> bool:
    try:
        return _git(root, "rev-parse", "--is-inside-work-tree", check=False).strip() == "true" and \
            bool(_git(root, "rev-parse", "--verify", "HEAD", check=False).strip())
    except (OSError, subprocess.SubprocessError):
        return False


def make(root: str, run_id: str) -> tuple[str, str]:
    """A worktree for run_id holding the lead's current tracked files (uncommitted edits included).
    Untracked new files are copied in too. Returns (path, base commit)."""
    base = _git(root, "stash", "create").strip() or _git(root, "rev-parse", "HEAD").strip()
    path = os.path.join(tempfile.gettempdir(), "herzian-worktrees", run_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    _git(root, "worktree", "add", "-q", "--detach", path, base)
    for rel in _git(root, "ls-files", "--others", "--exclude-standard", "-z").split("\0"):
        if rel:
            src, dst = os.path.join(root, rel), os.path.join(path, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            try:
                shutil.copy2(src, dst)
            except OSError:
                pass
    _git(path, "add", "-A")
    base = _git(path, "write-tree").strip()          # the tree the agent starts from, untracked files included
    return path, base


def patch_of(path: str, base_tree: str) -> str:
    _git(path, "add", "-A")
    return _git(path, "diff", "--cached", "--binary", base_tree)


def changed(path: str, base_tree: str) -> list[str]:
    """Files the agent changed in its worktree, relative to it."""
    _git(path, "add", "-A")
    return [f for f in _git(path, "diff", "--cached", "--name-only", base_tree).splitlines() if f.strip()]


def merge_back(root: str, path: str, base_tree: str) -> tuple[bool, str, str]:
    """Apply the agent's change to the lead's workspace. Returns (merged, message, patch). A change that does not
    apply leaves the lead's files and index exactly as they were (a failed three-way apply would leave conflict
    markers, so the touched files are restored)."""
    patch = patch_of(path, base_tree)
    if not patch.strip():
        return True, "no file changes", ""
    files = sorted({l[6:] for l in patch.splitlines() if l.startswith("+++ b/")} |
                   {l[6:] for l in patch.splitlines() if l.startswith("--- a/")})
    try:                                                  # applies cleanly: no merge needed
        _git(root, "apply", "--check", "--whitespace=nowarn", "-", input=patch)
        _git(root, "apply", "--whitespace=nowarn", "-", input=patch)
        return True, "merged " + ", ".join(files[:12]) + (" …" if len(files) > 12 else ""), patch
    except RuntimeError:
        pass
    saved = {}
    for rel in files:
        full = os.path.join(root, rel)
        try:
            with open(full, "rb") as f:
                saved[rel] = f.read()
        except OSError:
            saved[rel] = None
    index = os.path.join(_git(root, "rev-parse", "--git-dir").strip(), "index")
    index = index if os.path.isabs(index) else os.path.join(root, index)
    try:
        with open(index, "rb") as f:
            saved_index = f.read()
    except OSError:
        saved_index = None
    try:
        _git(root, "apply", "--3way", "--whitespace=nowarn", "-", input=patch)
        _git(root, "reset", "-q", "--", *files, check=False)   # merged into the files; leave the index as it was
        if saved_index is not None:
            with open(index, "wb") as f:
                f.write(saved_index)
        return True, "merged " + ", ".join(files[:12]) + (" …" if len(files) > 12 else ""), patch
    except RuntimeError as e:
        for rel, data in saved.items():                   # put the lead's files back exactly
            full = os.path.join(root, rel)
            if data is None:
                if os.path.exists(full):
                    os.remove(full)
            else:
                os.makedirs(os.path.dirname(full) or ".", exist_ok=True)
                with open(full, "wb") as f:
                    f.write(data)
        if saved_index is not None:
            with open(index, "wb") as f:
                f.write(saved_index)
        return False, f"conflict merging {', '.join(files[:6])}: {str(e)[:300]}", patch


def remove(root: str, path: str) -> None:
    try:
        _git(root, "worktree", "remove", "--force", path, check=False)
    finally:
        shutil.rmtree(path, ignore_errors=True)
