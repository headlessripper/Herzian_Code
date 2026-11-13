"""Plugins in the Claude Code format: a folder with `.claude-plugin/plugin.json`, and any of
`skills/<name>/SKILL.md`, `agents/*.md`, `commands/*.md` and `.mcp.json`.

Alpha reads them the same way Claude Code does, so plugins written for Claude Code (superpowers and the official
marketplace's plugins) install here unchanged:
- skills are listed to the cortex by name and description only; `use_skill` loads one's full text when it applies
  (so twenty skills cost a few hundred tokens, not twenty documents);
- agents become Alpha's agents (delegate / the Agents canvas);
- commands become skills the person can call by name;
- MCP servers start like any other connector.

Sources: a bundled plugin (shipped inside Alpha Code), a folder on this computer, a GitHub repo (`owner/repo`,
`owner/repo/sub/folder` or a URL), or `name@marketplace` from a marketplace (a repo with
`.claude-plugin/marketplace.json`). GitHub downloads use the codeload zip, so git is not needed."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import sys
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from Core.config import setting

MARKETPLACES = setting("ALPHA_AC_MARKETPLACES", "anthropics/claude-plugins-official,obra/superpowers-marketplace",
                       "Plugin marketplaces (GitHub owner/repo, comma-separated) shown in Settings > Plugins.")
FETCH_TIMEOUT_S = setting("ALPHA_AC_PLUGIN_FETCH_TIMEOUT_S", 60.0, "Seconds a plugin or marketplace download may take.")
SKILL_MAX_CHARS = setting("ALPHA_AC_SKILL_MAX_CHARS", 24000, "Characters of one skill's text use_skill returns.")


def bundled_dir() -> Path:
    base = Path(getattr(sys, "_MEIPASS", "")) / "Alpha_Code" if getattr(sys, "frozen", False) else Path(__file__).resolve().parents[1]
    return base / "plugins" / "bundled"


def frontmatter(text: str) -> tuple[dict, str]:
    """YAML-ish front matter (--- key: value ---) and the body after it."""
    if not text.startswith("---"):
        return {}, text
    end = text.find("\n---", 3)
    if end < 0:
        return {}, text
    meta: dict = {}
    head = text[3:end]
    try:
        import yaml
        v = yaml.safe_load(head)
        if isinstance(v, dict):
            meta = {str(k): v[k] for k in v}
    except Exception:
        for line in head.splitlines():
            k, sep, val = line.partition(":")
            if sep and k.strip():
                meta[k.strip()] = val.strip().strip('"').strip("'")
    return meta, text[end + 4:].lstrip("\n")


@dataclass
class Skill:
    name: str
    description: str
    path: str                    # the SKILL.md (or command .md)
    plugin: str = ""
    kind: str = "skill"          # skill | command

    def body(self) -> str:
        try:
            _, b = frontmatter(Path(self.path).read_text(encoding="utf-8", errors="replace"))
        except OSError as e:
            return f"error: could not read the skill: {e}"
        folder = Path(self.path).parent
        extra = sorted(p.relative_to(folder).as_posix() for p in folder.rglob("*")
                       if p.is_file() and p.name != "SKILL.md") if self.kind == "skill" else []
        if len(b) > SKILL_MAX_CHARS:
            b = b[:SKILL_MAX_CHARS] + "\n[... cut]"
        tail = ("\n\nFiles in this skill (read one with read_skill_file):\n" + "\n".join(f"- {e}" for e in extra[:60])) if extra else ""
        return b + tail


@dataclass
class AgentDef:
    id: str
    name: str
    description: str
    instructions: str
    tools: list[str] = field(default_factory=list)
    plugin: str = ""


@dataclass
class Plugin:
    id: str
    name: str
    description: str
    version: str
    root: str
    source: str = ""
    skills: list[Skill] = field(default_factory=list)
    agents: list[AgentDef] = field(default_factory=list)
    servers: list[dict] = field(default_factory=list)
    license: str = ""

    def view(self, installed: bool = True, enabled: bool = True) -> dict:
        return {"id": self.id, "name": self.name, "description": self.description, "version": self.version,
                "source": self.source, "installed": installed, "enabled": enabled, "license": self.license,
                "skills": [s.name for s in self.skills if s.kind == "skill"],
                "commands": [s.name for s in self.skills if s.kind == "command"],
                "agents": [a.name for a in self.agents], "servers": [s["name"] for s in self.servers]}


def _slug(s: str) -> str:
    return re.sub(r"[^a-z0-9._-]+", "-", s.lower()).strip("-") or "plugin"


def load(root: str | Path, source: str = "") -> Plugin:
    """Read a plugin folder. A folder without plugin.json still loads if it has skills/agents/commands."""
    root = Path(root)
    meta: dict = {}
    for p in (root / ".claude-plugin" / "plugin.json", root / "plugin.json"):
        if p.is_file():
            try:
                meta = json.loads(p.read_text(encoding="utf-8"))
            except ValueError:
                meta = {}
            break
    name = str(meta.get("name") or root.name)
    pid = _slug(name)
    plug = Plugin(pid, str(meta.get("displayName") or name), str(meta.get("description") or ""), str(meta.get("version") or ""), str(root), source,
                  license=str(meta.get("license") or ""))
    skills_dir = root / "skills"
    if skills_dir.is_dir():
        for sk in sorted(skills_dir.glob("*/SKILL.md")):
            m, b = frontmatter(sk.read_text(encoding="utf-8", errors="replace"))
            desc = str(m.get("description") or (b.strip().splitlines() or [""])[0])[:400]
            plug.skills.append(Skill(str(m.get("name") or sk.parent.name), desc, str(sk), pid))
    for cmd in sorted((root / "commands").glob("*.md")) if (root / "commands").is_dir() else []:
        m, b = frontmatter(cmd.read_text(encoding="utf-8", errors="replace"))
        desc = str(m.get("description") or (b.strip().splitlines() or [""])[0])[:300]
        plug.skills.append(Skill(cmd.stem, desc, str(cmd), pid, "command"))
    for ag in sorted((root / "agents").glob("*.md")) if (root / "agents").is_dir() else []:
        m, b = frontmatter(ag.read_text(encoding="utf-8", errors="replace"))
        tools = m.get("tools") or []
        if isinstance(tools, str):
            tools = [t.strip() for t in tools.split(",") if t.strip()]
        an = str(m.get("name") or ag.stem)
        plug.agents.append(AgentDef(f"{pid}:{_slug(an)}", an, str(m.get("description") or "")[:400], b.strip(),
                                    [str(t) for t in tools], pid))
    servers = meta.get("mcpServers")
    mcp_file = root / ".mcp.json"
    if isinstance(servers, str):
        mcp_file = root / servers
        servers = None
    if servers is None and mcp_file.is_file():
        try:
            servers = json.loads(mcp_file.read_text(encoding="utf-8")).get("mcpServers", {})
        except ValueError:
            servers = {}
    for sname, cfg in (servers or {}).items():
        if not isinstance(cfg, dict):
            continue
        sub = lambda v: str(v).replace("${CLAUDE_PLUGIN_ROOT}", str(root))   # noqa: E731
        plug.servers.append({"name": sname, "command": sub(cfg.get("command", "")),
                             "args": [sub(a) for a in cfg.get("args", [])],
                             "env": {k: sub(v) for k, v in (cfg.get("env") or {}).items()},
                             "url": cfg.get("url", "") if cfg.get("type") in ("http", "sse", "streamable-http") or cfg.get("url") else "",
                             "headers": cfg.get("headers") or {}})
    return plug


def bundled() -> list[Plugin]:
    d = bundled_dir()
    return [load(p, "bundled") for p in sorted(d.iterdir()) if p.is_dir()] if d.is_dir() else []


# ---- downloads ---------------------------------------------------------------------------------
def _http():
    import httpx
    return httpx.Client(timeout=FETCH_TIMEOUT_S, follow_redirects=True, headers={"User-Agent": "alpha-code"})


def parse_github(src: str) -> tuple[str, str, str, str] | None:
    """(owner, repo, ref, subfolder) from owner/repo[/sub], github.com URLs, or tree URLs."""
    s = src.strip().removesuffix(".git")
    m = re.match(r"^(?:https?://)?github\.com/([^/]+)/([^/#]+)(?:/tree/([^/]+)(/.*)?)?/?$", s)
    if m:
        return m.group(1), m.group(2), m.group(3) or "HEAD", (m.group(4) or "").strip("/")
    m = re.match(r"^([A-Za-z0-9_.-]+)/([A-Za-z0-9_.-]+)((?:/[^/]+)*)$", s)
    if m and not os.path.exists(s):
        return m.group(1), m.group(2), "HEAD", m.group(3).strip("/")
    return None


def fetch_github(owner: str, repo: str, ref: str, dest: Path) -> Path:
    """Download a repo as a zip and unpack it into dest; returns the repo's top folder."""
    with _http() as h:
        r = h.get(f"https://codeload.github.com/{owner}/{repo}/zip/{ref}")
        if r.status_code >= 400:
            raise ValueError(f"GitHub answered {r.status_code} for {owner}/{repo}")
        data = r.content
    dest.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        root = dest.resolve()
        for n in z.namelist():                              # never write outside dest
            target = (root / n).resolve()
            if root not in target.parents and target != root:
                raise ValueError("the download has a bad path")
        z.extractall(root)
    tops = [p for p in dest.iterdir() if p.is_dir()]
    return tops[0] if len(tops) == 1 else dest


def marketplace(repo: str) -> dict:
    """A marketplace's listing: {name, plugins: [{name, description, source}]}."""
    owner, name = repo.split("/", 1)
    with _http() as h:
        r = h.get(f"https://raw.githubusercontent.com/{owner}/{name}/HEAD/.claude-plugin/marketplace.json")
        if r.status_code >= 400:
            raise ValueError(f"{repo} has no marketplace.json ({r.status_code})")
        data = r.json()
    out = []
    for p in data.get("plugins", []):
        src = p.get("source")
        if isinstance(src, str):
            where = f"{repo}/{src.lstrip('./')}" if src.startswith("./") else src
        elif isinstance(src, dict):
            where = src.get("repo") or src.get("url") or ""
            if src.get("path"):
                where = f"{where}/{src['path'].strip('/')}"
        else:
            where = ""
        out.append({"name": p.get("name", ""), "description": p.get("description", ""), "source": where,
                    "version": p.get("version", ""), "category": p.get("category", "")})
    return {"name": data.get("name", repo), "repo": repo, "plugins": out}


DEFAULT_ON = {"superpowers"}     # bundled plugins turned on at the first run; the rest wait to be installed


class PluginStore:
    """Installed plugins: <home>/plugins/<id>/ (a copy), plus bundled ones turned on. State in plugins.json."""

    def __init__(self, home: str):
        self.dir = Path(home) / "plugins"
        self.dir.mkdir(parents=True, exist_ok=True)
        self.state_path = self.dir / "plugins.json"
        try:
            self.state = json.loads(self.state_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.state = {"installed": {}, "first": True}
        if self.state.pop("first", False):               # superpowers is on from the first run
            for p in bundled():
                if p.id not in DEFAULT_ON:
                    continue
                self.state["installed"][p.id] = {"root": "bundled:" + Path(p.root).name, "enabled": True, "source": "bundled"}
            self._save()

    def _save(self) -> None:
        tmp = self.state_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.state, indent=1), encoding="utf-8")
        os.replace(tmp, self.state_path)

    def _root(self, rec: dict) -> Path:
        r = rec["root"]
        return bundled_dir() / r.split(":", 1)[1] if r.startswith("bundled:") else Path(r)

    def installed(self, only_enabled: bool = False) -> list[tuple[Plugin, bool]]:
        out = []
        for pid, rec in self.state["installed"].items():
            if only_enabled and not rec.get("enabled", True):
                continue
            root = self._root(rec)
            if root.is_dir():
                p = load(root, rec.get("source", ""))
                p.id = pid
                out.append((p, rec.get("enabled", True)))
        return out

    def listing(self) -> list[dict]:
        have = {p.id: (p, on) for p, on in self.installed()}
        rows = [p.view(True, on) for p, on in have.values()]
        rows += [b.view(False, False) for b in bundled() if b.id not in have]
        return rows

    def install(self, source: str) -> Plugin:
        source = (source or "").strip()
        if not source:
            raise ValueError("say where the plugin is: a bundled name, a folder, owner/repo, a GitHub URL or name@marketplace")
        b = next((p for p in bundled() if p.id == source or p.name == source), None)
        if b is not None:
            self.state["installed"][b.id] = {"root": "bundled:" + Path(b.root).name, "enabled": True, "source": "bundled"}
            self._save()
            return b
        if "@" in source and not source.startswith(("http", "git@")):
            name, mk = source.split("@", 1)
            entry = next((e for e in marketplace(mk)["plugins"] if e["name"] == name), None)
            if entry is None:
                raise ValueError(f"{mk} has no plugin named {name}")
            return self.install(entry["source"])
        if os.path.isdir(os.path.expanduser(source)):
            root = Path(os.path.expanduser(source)).resolve()
            p = load(root, "folder")
            self.state["installed"][p.id] = {"root": str(root), "enabled": True, "source": str(root)}
            self._save()
            return p
        gh = parse_github(source)
        if gh is None:
            raise ValueError(f"{source} is not a folder, a GitHub repo or name@marketplace")
        owner, repo, ref, sub = gh
        tmp = self.dir / f".download-{_slug(repo)}"
        shutil.rmtree(tmp, ignore_errors=True)
        top = fetch_github(owner, repo, ref, tmp)
        root = top / sub if sub else top
        if not root.is_dir():
            shutil.rmtree(tmp, ignore_errors=True)
            raise ValueError(f"{owner}/{repo} has no folder {sub}")
        p = load(root, f"{owner}/{repo}" + (f"/{sub}" if sub else ""))
        if not (p.skills or p.agents or p.servers):
            shutil.rmtree(tmp, ignore_errors=True)
            raise ValueError(f"{source} has no skills, agents, commands or MCP servers (is it a marketplace? "
                             f"pick a plugin from it instead)")
        final = self.dir / p.id
        shutil.rmtree(final, ignore_errors=True)
        shutil.move(str(root), str(final))
        shutil.rmtree(tmp, ignore_errors=True)
        self.state["installed"][p.id] = {"root": str(final), "enabled": True, "source": p.source}
        self._save()
        return load(final, p.source)

    def remove(self, pid: str) -> None:
        rec = self.state["installed"].pop(pid, None)
        if rec and not rec["root"].startswith("bundled:"):
            root = Path(rec["root"])
            if self.dir in root.parents:                   # only folders this store made
                shutil.rmtree(root, ignore_errors=True)
        self._save()

    def toggle(self, pid: str, on: bool) -> None:
        if pid in self.state["installed"]:
            self.state["installed"][pid]["enabled"] = bool(on)
            self._save()

    # ---- what the session gets ----------------------------------------------------------------------
    def skills(self) -> dict[str, Skill]:
        out: dict[str, Skill] = {}
        for p, _ in self.installed(only_enabled=True):
            for s in p.skills:
                out.setdefault(s.name, s)
                out.setdefault(f"{p.id}:{s.name}", s)
        return out

    def agents(self) -> list[AgentDef]:
        return [a for p, _ in self.installed(only_enabled=True) for a in p.agents]

    def servers(self) -> list[tuple[str, dict]]:
        return [(p.id, s) for p, _ in self.installed(only_enabled=True) for s in p.servers]


def skill_index(skills: dict[str, Skill], own: list[dict] | None = None) -> str:
    """The short list the cortex sees: names and when to use each. Full text comes from use_skill."""
    seen, lines = set(), []
    for key, s in skills.items():
        if ":" in key or s.path in seen:
            continue
        seen.add(s.path)
        lines.append(f"- {s.name}{' (command)' if s.kind == 'command' else ''}: {s.description}")
    for c in own or []:
        lines.append(f"- {c['name']}: {c.get('perm') or ''}")
    if not lines:
        return ""
    return ("Skills you have. When one applies to what you are about to do, call use_skill with its name FIRST and "
            "follow what it says. Where a skill names Claude Code tools, use yours: Skill -> use_skill, Task or "
            "subagent -> spawn_subagent, TodoWrite -> note_decision, Bash -> run_command, Read/Write/Edit -> "
            "read_file/write_file/edit_file, WebFetch -> web_fetch or browse.\n" + "\n".join(lines))
