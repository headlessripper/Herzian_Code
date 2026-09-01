"""
Live demonstration of the CognitiveLoop. Run from Alpha_Project:

    python -m CognitiveLoop.demo

It builds a tiny world and shows the loop:
  1. start ignorant (max prediction error / surprise),
  2. learn to predict outcomes (error falls),
  3. detect a sudden change in the world (error spikes = surprise),
  4. relearn the new rules (error falls again).

All learning is driven by one signal: prediction error, written back into
GraphMemory as strengthened / weakened synapses.
"""

from __future__ import annotations

import os
import tempfile

from GraphMemory import GraphMemory
from GraphMemory.embeddings import HashingEmbedder

from .action import Effector
from .loop import CognitiveLoop
from .types import ActionResult, Observation


def bar(x: float, width: int = 30) -> str:
    n = int(round(x * width))
    return "#" * n + "-" * (width - n)


def main() -> None:
    path = os.path.join(tempfile.gettempdir(), "cognitive_loop_demo.sqlite")
    if os.path.exists(path):
        os.remove(path)

    # Fast, deterministic embedder this demo is about the loop, not semantics.
    memory = GraphMemory(path, embedder=HashingEmbedder(dim=512))

    # A tiny world: the current situation deterministically yields an outcome.
    world = {"sky_cloudy": "it_rains", "sky_clear": "stays_dry"}
    eff = Effector()
    eff.register("look_outside", lambda obs: ActionResult(outcome=world[obs.situation]))

    loop = CognitiveLoop(memory, eff)

    def run(label: str, situation: str, n: int) -> None:
        print(f"\n{label}")
        for i in range(n):
            c = loop.tick(Observation(situation=situation))
            pred = c.decision.predicted_outcome or "(none)"
            print(
                f"  tick {i+1:>2}  saw={situation:<10} "
                f"predicted={pred:<10} got={c.result.outcome:<10} "
                f"error [{bar(c.error.magnitude)}] {c.error.magnitude:.2f}"
            )

    print("=" * 72)
    print("Alpha CognitiveLoop - learning the weather by prediction error")
    print("=" * 72)

    run("Phase A - first encounters with 'cloudy' (knows nothing yet):", "sky_cloudy", 5)
    run("Phase B - first encounters with 'clear':", "sky_clear", 4)

    print("\n>>> The world CHANGES: cloudy skies now bring SNOW, not rain. <<<")
    world["sky_cloudy"] = "it_snows"

    run("Phase C - the change is detected as surprise, then relearned:", "sky_cloudy", 6)

    print(f"\nFinal memory: {memory.stats()}")
    print(
        "Notice: error is high on novelty and on the world-change, and falls as "
        "Alpha's predictions match reality - the same signal drives all of it."
    )
    memory.close()


if __name__ == "__main__":
    main()
