"""Herzian Code: Alpha's cognitive architecture working in a software environment.

Spec: docs/superpowers/specs/2026-11-10-alpha-code-backend-design.md

  instruments/  cortex adapters, tools, permissions, MCP, agents (what Alpha uses)
  contract.py   the cognitive contract every environment speaks
  journal.py    the append-only step journal (continuity)
  organs/       the task-side organs (they wrap the existing drives)
  core/         the persistent objective process
  gym/          invented repo families for the proofs
  proof/        the proof harness
  server/       the sidecar that serves the desktop app's contract
"""

__version__ = "0.3.4"   # the backend's version; self-update compares it with the newest release
