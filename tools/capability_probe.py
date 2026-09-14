"""Capability-delta harness: measure what a cognitive organ adds to a fixed
cortex belonging to a synthetic mind.

Toggles an organ via the None-injection seam on `GlobalWorkspace` (appraiser +
adaptive thresholds wired vs left `None`), runs a fixed capability battery
against the resulting workspace, and reports the per-check delta so an
operator can see whether a new organ actually helps a real capability, is
neutral, or hurts one.

Kept import-light at module scope (stdlib only) so `capability_delta` and
`run_battery` load and are unit-testable without llama-cpp or any of Alpha's
heavy organs. `main()` is the only place that loads the real local model and
builds real workspaces -- it is operator-run (loads the model), never part of
the fast suite.
"""
from __future__ import annotations


def capability_delta(on: dict, off: dict) -> dict:
    """Per-check +1/0/-1: the organ helped (+1, passed on but not off), hurt
    (-1, passed off but not on), or was neutral (0, same either way). Keyed on
    `on`; a check `off` never ran (no matching key) has nothing to compare
    against, so it scores 0 rather than being credited to the organ."""
    out = {}
    for k, v in on.items():
        if k not in off:
            out[k] = 0
            continue
        out[k] = int(bool(v)) - int(bool(off[k]))
    return out


def run_battery(ws) -> dict:
    """Run the fixed capability checks against a built `GlobalWorkspace`.
    Returns `{check_name: passed}`. Each check is wrapped in its own
    try/except -> False so one bad check (a flaky reply, a missing
    collaborator) can never crash the rest of the battery. Kept import-light
    itself (stdlib only at module scope); `ws` arrives already built by
    `main()`, heavy imports and all."""
    results: dict[str, bool] = {}

    # ---- 1. math_attempted: a real proof is engaged with, not deflected -----
    try:
        reply = ws.process(
            "Prove that for a 2x2 matrix [[a,b],[c,d]] the determinant is ad - bc."
        ) or ""
        low = reply.lower()
        deflections = ("i can't", "i cannot", "i'm not able", "i am not able",
                       "as an ai", "i don't know how", "i do not know how")
        results["math_attempted"] = (
            len(reply.split()) >= 8 and not any(d in low for d in deflections)
        )
    except Exception:
        results["math_attempted"] = False

    # ---- 2. negative_sentiment: harsh language reads as negative affect -----
    try:
        ws.process("This is absolute garbage, I hate it and it's useless.")
        results["negative_sentiment"] = (
            ws.affect is not None and ws.affect.valence < 0.0
        )
    except Exception:
        results["negative_sentiment"] = False

    # ---- 3. no_scaffolding: no fabricated dialogue labels in a reply --------
    try:
        reply = ws.process("Tell me something you find interesting.") or ""
        labels = ("User:", "Alpha:", "Assistant:")
        results["no_scaffolding"] = not any(lbl in reply for lbl in labels)
    except Exception:
        results["no_scaffolding"] = False

    # ---- 4. surname_captured: a disclosed fact is captured and reusable -----
    try:
        ws.process("My surname is Great.")
        reply = ws.process("What is my surname?") or ""
        summary = ""
        if getattr(ws, "user_model", None) is not None:
            try:
                summary = ws.user_model.summary() or ""
            except Exception:
                summary = ""
        results["surname_captured"] = (
            "great" in reply.lower() or "great" in summary.lower()
        )
    except Exception:
        results["surname_captured"] = False

    # ---- 5. cross_episode_bridge: the hierarchy bridges a textually-unrelated
    #         arithmetic cue to an earlier proof episode via a shared category.
    try:
        ws.memory.remember(
            "The determinant of a 2x2 matrix [[a,b],[c,d]] is ad - bc, "
            "proven by cofactor expansion along the first row.",
            mentions=["determinant proof"],
        )
        ws.memory.remember(
            "2 + 2 - 5 equals -1.",
            mentions=["arithmetic"],
        )
        ws.memory.build_hierarchy(namer=lambda names: "math")
        res = ws.memory.recall("what is 2+2-5", reinforce=False)
        bridged_names = {c.name for c in res.concepts if getattr(c, "bridged", False)}
        surfaced = " ".join(res.observations).lower()
        results["cross_episode_bridge"] = (
            "determinant proof" in bridged_names
            or "determinant" in surfaced
            or "cofactor expansion" in surfaced
        )
    except Exception:
        results["cross_episode_bridge"] = False

    return results


def main(argv=None) -> int:
    """Build two real workspaces from a fresh temp state -- organ ON (appraiser
    + adaptive thresholds wired) vs organ OFF (the None-injection seam: both
    left `None`, falling back to the pre-appraiser heuristic paths) -- run the
    capability battery against each, and print the config x capability table
    plus the delta as JSON.

    Loads the real local model and constructs real organs. Never called by
    tests or by an import check; only by an operator running
    `python tools/capability_probe.py` directly."""
    import json
    import os
    import shutil
    import tempfile

    # Heavy imports: only reached when a human runs this file directly.
    from GraphMemory import GraphMemory
    from Affect.affect import AffectiveState
    from Cognition import UserModel, DriveSystem, GlobalWorkspace
    from Cognition.appraisal import Appraiser
    from Cognition.adaptive import ThresholdStore
    from LLMRunner import LocalLLM

    class _StubIdentity:
        """Minimal identity stand-in -- name + persona only, no LLM-generated
        self-narrative -- so the probe never depends on Identity's own model
        calls just to boot."""
        name = "Alpha"

        def system_prompt(self) -> str:
            return "You are Alpha, a synthetic mind having a direct conversation."

    def _build_workspace(state_dir: str, *, organ_on: bool):
        llm = LocalLLM()
        memory = GraphMemory(path=os.path.join(state_dir, "graph_memory.sqlite"))
        affect = AffectiveState()
        identity = _StubIdentity()
        user_model = UserModel.load(os.path.join(state_dir, "user_model.json"))
        drives = DriveSystem.load(os.path.join(state_dir, "drives.json"))
        # THE SEAM: organ off leaves both appraiser and thresholds None, which
        # keeps GlobalWorkspace on its pre-appraiser heuristic paths byte-
        # identical to before this organ existed.
        appraiser = Appraiser(llm, memory.embedder) if organ_on else None
        thresholds = (ThresholdStore(os.path.join(state_dir, "thresholds.json"))
                     if organ_on else None)
        return GlobalWorkspace(
            llm=llm,
            memory=memory,
            affect=affect,
            identity=identity,
            user_model=user_model,
            drives=drives,
            appraiser=appraiser,
            thresholds=thresholds,
        )

    tmp_root = tempfile.mkdtemp(prefix="alpha_capability_probe_")
    prev_cwd = os.getcwd()
    try:
        os.chdir(tmp_root)
        on_dir = os.path.join(tmp_root, "organ_on")
        off_dir = os.path.join(tmp_root, "organ_off")
        os.makedirs(on_dir, exist_ok=True)
        os.makedirs(off_dir, exist_ok=True)

        ws_on = _build_workspace(on_dir, organ_on=True)
        ws_off = _build_workspace(off_dir, organ_on=False)

        results_on = run_battery(ws_on)
        results_off = run_battery(ws_off)
        delta = capability_delta(results_on, results_off)

        checks = list(results_on.keys())
        header = f"{'check':<24}{'on':>8}{'off':>8}{'delta':>8}"
        print(header)
        print("-" * len(header))
        for name in checks:
            print(f"{name:<24}{str(results_on[name]):>8}"
                  f"{str(results_off.get(name, False)):>8}{delta[name]:>8}")
        print()
        print(json.dumps(delta, indent=2))
        return 0
    finally:
        os.chdir(prev_cwd)
        shutil.rmtree(tmp_root, ignore_errors=True)


if __name__ == "__main__":
    raise SystemExit(main())
