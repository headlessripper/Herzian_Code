"""The command library: every terminal command an operator can run on Alpha,
with what it does and what it touches. The Mind Console's Library tab renders
this list; a test checks each entry against the scripts and flags it names.

Each command is written with `{py}`, which becomes the project's Python
(`.venv/Scripts/python` on Windows) when served.
"""
from __future__ import annotations

import os
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# effect tags: what running the command costs or changes
LOADS_MODEL = "loads the language model"
LIVE_STATE = "reads or writes live state/"
READ_ONLY = "read-only"
SLOW = "slow (minutes to hours)"

COMMANDS: list[dict] = [
    # ---- run Alpha ----------------------------------------------------------
    {"group": "Run Alpha", "title": "Start everything",
     "cmd": "{py} Main.py",
     "desc": "Boots the mind, serves the chat (/) and the Mind Console (/console), and opens "
             "the console in your browser. Ctrl+C stops it and flushes memory.",
     "tags": [LIVE_STATE, LOADS_MODEL]},
    {"group": "Run Alpha", "title": "Start with voice commands",
     "cmd": "ALPHA_MAIN_VOICE=true {py} Main.py",
     "desc": "Same as above, and also listens on the microphone for commands that open "
             "with a wake word (ALPHA_WAKE_WORDS). Set ALPHA_MAIN_VOICE=true in .env to make "
             "it the default.",
     "tags": [LIVE_STATE, LOADS_MODEL]},
    {"group": "Run Alpha", "title": "Web server only",
     "cmd": "{py} -m Interface.WebUI.server",
     "desc": "Serves the chat and console and boots the mind, without opening a browser.",
     "tags": [LIVE_STATE, LOADS_MODEL]},

    # ---- Proving Ground --------------------------------------------------------
    {"group": "Proving Ground", "title": "Smoke run (baseline)",
     "cmd": "{py} -m ProvingGround run --tier smoke --notes baseline",
     "desc": "Every smoke scenario x every config (full mind, each organ off, bare LLM), "
             "one trial each, in throwaway sandboxes. Prints the scorecard; exits 1 on a "
             "regression.",
     "tags": [LOADS_MODEL, SLOW]},
    {"group": "Proving Ground", "title": "Quick mind-vs-cortex check",
     "cmd": "{py} -m ProvingGround run --tier smoke --configs full,bare_llm",
     "desc": "Only the full mind and the bare LLM: the fastest answer to 'does Alpha beat "
             "its cortex?'.",
     "tags": [LOADS_MODEL, SLOW]},
    {"group": "Proving Ground", "title": "Full run",
     "cmd": "{py} -m ProvingGround run --tier full",
     "desc": "The whole battery, 3 trials per cell (ALPHA_PG_TRIALS_FULL). An overnight job.",
     "tags": [LOADS_MODEL, SLOW]},
    {"group": "Proving Ground", "title": "Predictive organ curricula",
     "cmd": "{py} -m ProvingGround run --tier pc",
     "desc": "Planted-structure curricula scored for the v1 organ, v2 with a user-only cue, "
             "and v2 (what Alpha runs). Embeddings only: seconds, no language model.",
     "tags": []},
    {"group": "Proving Ground", "title": "One scenario",
     "cmd": "{py} -m ProvingGround run --tier full --scenario fact_survives_sleep",
     "desc": "Run a single scenario (repeat --scenario for more). Scenario ids are in "
             "ProvingGround/scenarios/.",
     "tags": [LOADS_MODEL]},
    {"group": "Proving Ground", "title": "More trials",
     "cmd": "{py} -m ProvingGround run --tier smoke --trials 3",
     "desc": "Override the trials per scenario x config (smoke defaults to 1).",
     "tags": [LOADS_MODEL, SLOW]},
    {"group": "Proving Ground", "title": "Keep sandboxes for debugging",
     "cmd": "{py} -m ProvingGround run --tier smoke --scenario bridge_after_hierarchy --keep",
     "desc": "Leaves each trial's sandbox state on disk (the temp folder is printed in the "
             "log) so you can inspect what the mind stored.",
     "tags": [LOADS_MODEL]},
    {"group": "Proving Ground", "title": "Self-graded judge checks",
     "cmd": "{py} -m ProvingGround run --tier full --judge",
     "desc": "Enables 'judge' checks, where the cortex grades a reply against a rubric. "
             "Biased (it grades itself), so never the only check on a capability.",
     "tags": [LOADS_MODEL, SLOW]},
    {"group": "Proving Ground", "title": "Latest scorecard",
     "cmd": "{py} -m ProvingGround report",
     "desc": "Prints the latest finished run: pass rates, mind value, organ values, and "
             "regressions against the previous comparable run.",
     "tags": [READ_ONLY]},
    {"group": "Proving Ground", "title": "A specific run",
     "cmd": "{py} -m ProvingGround report --run 1",
     "desc": "Prints the scorecard of run #1 (run ids are in the console's Runs tab).",
     "tags": [READ_ONLY]},
    {"group": "Proving Ground", "title": "List scenarios and runs",
     "cmd": "{py} -m ProvingGround list",
     "desc": "Every scenario with its tier and checks, and the 10 most recent runs.",
     "tags": [READ_ONLY]},

    # ---- predictive organ + diagnostics ---------------------------------------------
    {"group": "Diagnostics", "title": "Is the predictive organ learning?",
     "cmd": "{py} tools/pc_eval.py",
     "desc": "Trains fresh v1 and v2 organs on your real conversation history and scores "
             "held-out turns against 'same as last turn' and 'average turn', with a "
             "shuffled control. Never touches the live organ.",
     "tags": [READ_ONLY]},
    {"group": "Diagnostics", "title": "Nonlinear or linear? History or not?",
     "cmd": "{py} tools/pc_capacity.py",
     "desc": "Ridge regression vs a backprop MLP (with and without history), nearest-neighbour "
             "recall and the v2/v3 organs on the planted curricula. Add --source live for your "
             "history or --source replay for the organ's buffer. Never touches the live organ.",
     "tags": [READ_ONLY]},
    {"group": "Diagnostics", "title": "Prepare the pretraining corpus",
     "cmd": "{py} tools/pc_pretrain.py prepare",
     "desc": "Downloads DailyDialog, Topical-Chat, EmpatheticDialogues and BlendedSkillTalk "
             "(~130 MB, non-commercial licences) into data/corpora, embeds every utterance "
             "(cached per set) and writes data/pc_corpus.npz (~355 MB). Alpha's predictive organ "
             "then pretrains on it while asleep. --source NAME picks sets; --source FILE_OR_DIR "
             "adds your own dialogues. Run it on the laptop that runs the mind.",
     "tags": []},
    {"group": "Diagnostics", "title": "Does pretraining help?",
     "cmd": "{py} tools/pc_pretrain.py eval",
     "desc": "Fresh organs with vs without pretraining, scored on held-out borrowed dialogue, "
             "the planted curricula and your history. Never touches the live organ.",
     "tags": [READ_ONLY]},
    {"group": "Diagnostics", "title": "Evaluate a fork's history",
     "cmd": "{py} tools/pc_eval.py --state ProvingGround/forks/NAME",
     "desc": "The same evaluation on a fork's state instead of the live one.",
     "tags": [READ_ONLY]},
    {"group": "Diagnostics", "title": "Change the train/test split",
     "cmd": "{py} tools/pc_eval.py --split 0.7 --epochs 2",
     "desc": "Train on 70% of history for 2 passes, score the rest.",
     "tags": [READ_ONLY]},
    {"group": "Diagnostics", "title": "Organ on/off capability probe",
     "cmd": "{py} tools/capability_probe.py",
     "desc": "The Phase 7.4 five-check battery with the appraiser organ on vs off, in a "
             "temporary state. Superseded by the Proving Ground but still runnable.",
     "tags": [LOADS_MODEL]},
    {"group": "Diagnostics", "title": "Plasticity check (headless)",
     "cmd": "{py} tools/plasticity_probe.py eval",
     "desc": "Checks surprise falls as a pattern repeats and spikes on novelty, and that "
             "the organ runs on the GPU when there is one. No language model.",
     "tags": []},
    {"group": "Diagnostics", "title": "Plasticity live demo",
     "cmd": "{py} tools/plasticity_probe.py chat",
     "desc": "Boots the whole mind and prints the organ's surprise each turn while you chat.",
     "tags": [LIVE_STATE, LOADS_MODEL]},
    {"group": "Diagnostics", "title": "Quarantine corrupt state (dry run)",
     "cmd": "{py} tools/quarantine_state.py",
     "desc": "Lists which live state files the quarantine would clean. Changes nothing.",
     "tags": [READ_ONLY]},
    {"group": "Diagnostics", "title": "Quarantine corrupt state (apply)",
     "cmd": "{py} tools/quarantine_state.py --apply",
     "desc": "Backs up, then drops unreadable autobiography chapters and a corrupt "
             "self-narrative from live state.",
     "tags": [LIVE_STATE]},

    # ---- settings ------------------------------------------------------------------
    {"group": "Settings (.env)", "title": "Check settings",
     "cmd": "{py} -m Core.config check",
     "desc": "Counts the registered settings and lists keys in .env that no code reads "
             "(typos).",
     "tags": [READ_ONLY]},
    {"group": "Settings (.env)", "title": "Add missing settings to .env",
     "cmd": "{py} -m Core.config sync",
     "desc": "Appends every setting .env doesn't have yet, with its default and a "
             "description. Existing values are never changed.",
     "tags": []},
    {"group": "Settings (.env)", "title": "Regenerate .env.example",
     "cmd": "{py} -m Core.config example",
     "desc": "Rewrites .env.example with every setting, its default and its description.",
     "tags": []},
    {"group": "Settings (.env)", "title": "Run with another settings file",
     "cmd": "ALPHA_ENV_FILE=experiment.env {py} Main.py",
     "desc": "Loads a different settings file for this run only (ALPHA_ENV_FILE=none loads "
             "none and uses the code defaults).",
     "tags": [LIVE_STATE, LOADS_MODEL]},
    {"group": "Settings (.env)", "title": "Run on a separate state folder",
     "cmd": "ALPHA_STATE_DIR=ProvingGround/forks/NAME {py} Main.py",
     "desc": "Runs Alpha on a fork (or any folder) instead of the live state/. Useful for "
             "chatting with a trained fork before promoting it.",
     "tags": [LOADS_MODEL]},

    # ---- tests -----------------------------------------------------------------------
    {"group": "Tests", "title": "Fast test suite",
     "cmd": "{py} -m pytest -q",
     "desc": "Every model-free test (~3 minutes). Always runs on code defaults, never your .env.",
     "tags": []},
    {"group": "Tests", "title": "One area",
     "cmd": "{py} -m pytest -q ProvingGround",
     "desc": "Tests of one package (any folder or test file path works).",
     "tags": []},
    {"group": "Tests", "title": "Integration tests",
     "cmd": "{py} -m pytest -q -m integration",
     "desc": "The heavy tests that load the local language model.",
     "tags": [LOADS_MODEL, SLOW]},
]


def python_prefix() -> str:
    """How to invoke this project's Python from its root."""
    exe = os.path.abspath(sys.executable)
    try:
        rel = os.path.relpath(exe, ROOT)
    except ValueError:              # another drive on Windows
        return "python"
    if rel.startswith(".."):
        return "python"
    rel = rel.replace("\\", "/")
    return rel[:-4] if rel.lower().endswith(".exe") else rel


def powershell(cmd: str) -> str | None:
    """`KEY=VALUE rest` (bash) as PowerShell; None when there's no prefix."""
    head, _, rest = cmd.partition(" ")
    key, eq, val = head.partition("=")
    if not eq or not key.isupper():
        return None
    return f'$env:{key}="{val}"; {rest}'


def library() -> list[dict]:
    py = python_prefix()
    out = []
    for c in COMMANDS:
        cmd = c["cmd"].replace("{py}", py)
        out.append({**c, "cmd": cmd, "ps": powershell(cmd)})
    return out
