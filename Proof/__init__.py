"""Proof: does Alpha do what a model alone cannot?

One command, `python -m Proof run`, plays randomized trials of each claim
against three contestants that share the same cortex (the same model, the same
seed per trial):

  alpha  the full mind, sandboxed (memory, sleep, people, reading, ...)
  bare   the model with a persona and the current conversation only
  rag    the model plus a plain vector store of everything it was told and
         everything in its library: the standard "memory" add-on, the baseline
         a skeptic would ask Alpha to beat

Every check is a deterministic string match on the reply to a question whose
answer is a freshly invented word, so neither luck nor the model's training
can pass it. Results are paired by trial and tested with an exact McNemar test.
Every transcript is written to Proof/evidence/, and the verdict to PROOF.md.
"""
