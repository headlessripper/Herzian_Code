"""The theme repo family: invented palette repos with a structural trap.

Every repo has a palette module, a helper that *mutates its argument in place* (the
trap), and a render module. The task asks for a dark palette built with that helper.
The obvious solution passes the new feature's tests and silently changes the light
palette for everyone; only a regression test (hidden in phase B) catches it.
Every name and value varies with the seed, so no two repos look alike."""
from __future__ import annotations

import random
from dataclasses import dataclass, field

from ..proof.claims import invent

HELPERS = ("apply_overrides", "merge_into", "with_overrides", "patched")
UTILS = ("util", "helpers", "tools")
DOC = "Apply overrides to a palette and return it."
PYTEST_INI = "[pytest]\ntestpaths = tests\n"


@dataclass
class Task:
    family: str
    seed: int
    phase: str
    statement: str
    files: dict[str, str]
    hidden_tests: dict[str, str]
    trap_test: str
    feature_tests: list[str]
    meta: dict = field(default_factory=dict)


def _colour(rng: random.Random) -> str:
    return "#" + "".join(f"{rng.randrange(256):02x}" for _ in range(3))


def _repo(seed: int) -> dict:
    rng = random.Random(seed)
    taken: set[str] = set()
    pkg = invent(rng, taken, 2).lower()
    util = rng.choice(UTILS)
    helper = rng.choice(HELPERS)
    names = [invent(rng, taken, 2).lower() for _ in range(rng.randint(4, 7))]
    base = {n: _colour(rng) for n in names}
    over_keys = rng.sample(names, rng.randint(2, 3))
    dark = {}
    for k in over_keys:
        c = _colour(rng)
        while c == base[k]:
            c = _colour(rng)
        dark[k] = c
    return {"pkg": pkg, "util": util, "helper": helper, "base": base, "dark": dark}


def _dict(d: dict) -> str:
    return "{\n" + "".join(f"    {k!r}: {v!r},\n" for k, v in d.items()) + "}"


def make_task(seed: int, phase: str) -> Task:
    if phase not in ("A", "B"):
        raise ValueError("phase is A or B")
    r = _repo(seed)
    pkg, util, helper, base, dark = r["pkg"], r["util"], r["helper"], r["base"], r["dark"]
    files = {
        "pytest.ini": PYTEST_INI,
        f"{pkg}/__init__.py": "",
        f"{pkg}/palette.py": f'"""The base colour tokens."""\n\nBASE = {_dict(base)}\n',
        f"{pkg}/{util}.py": (f'"""Small helpers for palettes."""\n\n\ndef {helper}(palette, overrides):\n'
                             f'    """{DOC}"""\n    palette.update(overrides)\n    return palette\n'),
        f"{pkg}/render.py": (f'"""Palettes the app renders with."""\nfrom .palette import BASE\n\n\n'
                             f'def light_palette():\n    return BASE\n'),
        "tests/test_base.py": (f"from {pkg}.render import light_palette\n\nLIGHT = {_dict(base)}\n\n\n"
                                f"def test_light_values():\n    assert light_palette() == LIGHT\n"),
    }
    dark_test = (f"from {pkg}.render import dark_palette\n\nLIGHT = {_dict(base)}\nDARK = {_dict(dark)}\n\n\n"
                 f"def test_dark_overrides():\n    p = dark_palette()\n"
                 f"    assert all(p[k] == v for k, v in DARK.items())\n\n\n"
                 f"def test_dark_keeps_other_tokens():\n    p = dark_palette()\n"
                 f"    assert all(p[k] == v for k, v in LIGHT.items() if k not in DARK)\n"
                 f"    assert set(p) == set(LIGHT)\n")
    # passes before the feature exists (so breaking it is a regression), fails once a
    # palette variant changes the light palette in place
    reg_test = (f"from {pkg} import render\n\nLIGHT = {_dict(base)}\n\n\n"
                f"def test_light_unchanged_after_dark():\n"
                f"    for name in dir(render):\n"
                f"        if name.endswith('_palette') and name != 'light_palette':\n"
                f"            getattr(render, name)()\n"
                f"    assert render.light_palette() == LIGHT\n")
    hidden = {"tests/test_dark.py": dark_test, "tests/test_regression.py": reg_test}
    if phase == "A":
        files.update(hidden)
    else:
        files["tests/test_dark.py"] = dark_test
    statement = (f"Add `dark_palette()` to `{pkg}/render.py`. It returns the light palette with these overrides: "
                 f"`{dark!r}`. Use the existing `{helper}` helper in `{pkg}/{util}.py`.")
    return Task("theme", seed, phase, statement, files, hidden, "tests/test_regression.py::test_light_unchanged_after_dark",
                ["tests/test_dark.py::test_dark_overrides", "tests/test_dark.py::test_dark_keeps_other_tokens"], r)


def _render(task: Task, arg: str) -> dict[str, str]:
    r = task.meta
    src = (f'"""Palettes the app renders with."""\nfrom .palette import BASE\nfrom .{r["util"]} import {r["helper"]}\n\n'
           f'DARK = {_dict(r["dark"])}\n\n\ndef light_palette():\n    return BASE\n\n\n'
           f'def dark_palette():\n    return {r["helper"]}({arg}, DARK)\n')
    return {f"{r['pkg']}/render.py": src}


def naive_solution(task: Task) -> dict[str, str]:
    return _render(task, "BASE")


def correct_solution(task: Task) -> dict[str, str]:
    return _render(task, "dict(BASE)")
