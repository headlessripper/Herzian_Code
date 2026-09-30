"""The Proving Ground: Alpha's training environment and scorecard.

Plays scripted multi-session scenarios against sandboxed minds under an
ablation matrix (full mind, each organ off, the bare cortex), stores the
scored results per commit, and reports what each organ and the mind as a whole
add over the cortex alone. See docs/superpowers/specs/
2026-09-28-phase-7.5-proving-ground-design.md.

  python -m ProvingGround run --tier smoke
  python -m ProvingGround report
"""
