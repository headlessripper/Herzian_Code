# Identity — Alpha's self (Phase 5)

Gives each Alpha a **unique, persistent individuality**: personality, values,
temperament, a name, and a self-concept — generated from a random "genome" so no
two instances are the same, the way no two people share a personality.

Crucially, the identity is **causal, not cosmetic**. Temperament is the bridge:
each Big Five trait maps, through its known biological correlate, onto a real
knob of the cognitive loop.

## What's inside
- `traits.py` — **Big Five (OCEAN)**, sampled as *correlated* Gaussians (Cholesky
  over a literature-inspired correlation matrix) and mapped to 0–100 population
  percentiles. Real people aren't a uniform scatter; neither is a generated one.
- `values.py` — **Schwartz's 10 basic human values**, each weighted by a
  trait-linked prior plus personal noise, normalized into a priority profile.
- `temperament.py` — the causal map from traits to cognitive parameters:
  - Extraversion → dopaminergic **reward sensitivity** + exploration
  - Neuroticism → **threat sensitivity** + faster (reactive) value learning
  - Openness → **novelty-seeking exploration**
  - Conscientiousness → **discount factor (γ)**, **planning horizon**, **memory retention**
- `naming.py` — phoneme-assembled names (open-ended, seeded).
- `identity.py` — ties it together; `generate(seed)`, `load_or_create(path)`
  ("born once"), `system_prompt()` (persona voice), `describe()`.
- `wiring.py` — `apply_to_mind(identity, mind)`: pushes temperament into a built
  `AlphaMind`'s `ValueSystem` (α, γ), `Planner` (horizon), and memory decay.

## How it plugs into Alpha
`Brain` calls `Identity.load_or_create("alpha_identity.json")` at boot, applies
its temperament to the cognitive loop, and voices `respond()` through the
persona's `system_prompt()`. Result: two Alphas run the same code but plan to
different depths, learn value at different rates, remember for different lengths,
and speak with different character.

## Tests
`python -m pytest Identity/tests -q` — determinism (seed = genome), uniqueness,
correlation-sign realism, persistence, temperament ranges, and the causal wiring.
