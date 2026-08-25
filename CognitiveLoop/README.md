# CognitiveLoop — Phase 2 of Alpha

The perception → reasoning → action → reflection loop. Standalone and tested;
built on top of GraphMemory (Phase 1). Hooked into Alpha in a later phase.

## The one idea: prediction error

Human learning across all four stages runs on a single signal — the gap between
what was expected and what happened. CognitiveLoop makes that literal:

```
observation ─▶ PERCEIVE ─▶ REASON ─▶ ACT ─▶ REFLECT ─┐
                  ▲            (predict)   (world)   (score + learn)
                  └──────────── prediction error ─────┘
```

Every turn, reflection computes `error = 1 - P(actual | situation, action)` from
memory *before* updating it, then writes the lesson back into GraphMemory. Novel
or changed situations produce large error; well-predicted ones produce ~0.

## Stage → brain → code

| Stage | Brain | Code |
|---|---|---|
| **Perceive** | predictive processing; novelty = surprise | `perception.py` — builds a `Percept`, `surprise = 1/(1+familiarity)` from memory |
| **Reason** | prefrontal weighs options, forecasts outcome | `reasoning.py` — `HeuristicReasoner` picks an action (policy) and predicts its outcome from memory |
| **Act** | motor output changes the world | `action.py` — `Effector` runs a registered tool |
| **Reflect** | error detection; synapses adjust | `reflection.py` — prediction error → strengthen right synapse, **weaken wrong one (extinction)** |
| Working memory | ~7-item scratchpad of goals/context | `working_memory.py` |
| Orchestration | — | `loop.py` — `CognitiveLoop.tick / run / run_stream` |

## Try it

```bash
# from the Alpha_Project folder
python -m CognitiveLoop.demo
python -m pytest CognitiveLoop/tests -q
```

The demo shows Alpha start ignorant (error 1.0), learn to predict the weather
(error → 0), then a **world-change** spike the error back to 1.0 followed by fast
relearning — all from prediction error.

## Use it

```python
from GraphMemory import GraphMemory
from CognitiveLoop import CognitiveLoop, Effector, Observation, ActionResult

memory = GraphMemory("alpha_memory.sqlite")

eff = Effector()
eff.register("look_outside", lambda obs: ActionResult(outcome=check_weather()))

loop = CognitiveLoop(memory, eff)
cycle = loop.tick(Observation(situation="sky_cloudy"))
print(cycle.decision.predicted_outcome, cycle.result.outcome, cycle.error.magnitude)
```

## The seams to Alpha (later phases)

- **Reasoner** (`reasoning.py`) is a Protocol. Alpha's **LLM drops in here** as a
  smarter reasoner — choosing actions and forecasting outcomes in language —
  without changing the loop.
- **Effector** tools become Alpha's real system actions (the existing
  `command_map`, subprocess calls, etc.).
- **Perceptor** inputs become Alpha's real signals (screen, files, mic, time).

## What Phase 2 deliberately leaves to Phase 3

Action *selection* here is a simple policy (default: first action). Choosing the
*best* action — value/dopamine, a hierarchical goal tree (PFC: abstract goal →
subgoals → concrete actions), and inhibitory control — is the **world model +
goals** phase. This loop already carries goals in working memory and produces the
prediction-error signal that Phase 3's value learning will consume.
```
