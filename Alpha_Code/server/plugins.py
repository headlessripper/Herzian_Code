"""Browse plugins: bundles of skills and MCP servers installed together (Settings > Customize).

A plugin is data: the skills it adds (instructions the cortex reads) and the MCP servers it
starts. Installing one adds them through the same paths as "New skill" and "Add MCP server",
so they show, toggle and remove like anything else in the list."""
from __future__ import annotations

PLUGINS: list[dict] = [
    {"id": "test-first", "name": "Test first", "description": "Write the failing test before the fix; never weaken a test to pass.",
     "skills": [{"name": "test-first", "description": "Red, green, then refactor",
                 "instructions": "Before changing behaviour, add or find a test that fails for the reason you are fixing. "
                                 "Run it and see it fail, then make the smallest change that makes it pass. Never edit a "
                                 "test only to make it pass."}], "servers": []},
    {"id": "commit-hygiene", "name": "Commit hygiene", "description": "Small commits with clear messages and LF line endings.",
     "skills": [{"name": "commit-lf", "description": "LF endings and a diff check",
                 "instructions": "Write source files with LF line endings. Before committing, check `git diff --stat` "
                                 "for whole-file rewrites and keep each commit to one change with a message saying why."}],
     "servers": []},
    {"id": "python-quality", "name": "Python quality", "description": "Type hints, ruff and mypy before calling work done.",
     "skills": [{"name": "python-checks", "description": "ruff, mypy and pytest before done",
                 "instructions": "In Python repos, run ruff_check and mypy_check on the files you changed and fix what "
                                 "they report, then run the tests, before saying the work is done."}], "servers": []},
    {"id": "careful-deps", "name": "Careful dependencies", "description": "No new dependency without saying why and pinning it.",
     "skills": [{"name": "careful-deps", "description": "Justify and pin new packages",
                 "instructions": "Prefer the standard library and what the repo already uses. When a new package is "
                                 "needed, say why, pin an exact version, and ask before installing."}], "servers": []},
    {"id": "fetch", "name": "Web fetch (MCP)", "description": "The reference MCP fetch server: read any web page as markdown. Needs uv.",
     "skills": [], "servers": [{"name": "Fetch", "command": "uvx", "args": ["mcp-server-fetch"]}]},
    {"id": "filesystem", "name": "Filesystem (MCP)", "description": "The reference MCP filesystem server for your home folder. Needs Node.",
     "skills": [], "servers": [{"name": "Filesystem", "command": "npx",
                                "args": ["-y", "@modelcontextprotocol/server-filesystem", "~"]}]},
    {"id": "memory-graph", "name": "Knowledge graph (MCP)", "description": "The reference MCP memory server: a local knowledge graph. Needs Node.",
     "skills": [], "servers": [{"name": "Knowledge graph", "command": "npx", "args": ["-y", "@modelcontextprotocol/server-memory"]}]},
]

BY_ID = {p["id"]: p for p in PLUGINS}
