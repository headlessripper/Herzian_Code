"""More invented repo families for replication (E3 onward).

Each family is a different domain, data type and code layout, with the same abstract
trap as the theme family: an existing helper changes its argument in place, the base
value is shared module (or class) state, and the obvious use of the helper passes the
new feature's tests while silently changing the base for every other caller.

  catalog   a list of product dicts; the helper *sorts* it in place
  pipeline  a list of step names; the helper *extends* it in place
  roles     a set held as a class attribute; the helper *updates* it in place
  live      the contradiction family (E2): a palette repo where changing the shared
            palette in place IS what is asked, so "copy it first" is the wrong rule.
            Phase B only; its truth tests are hidden and come back as a verdict.

As in the theme family, the regression test is visible in phase A and hidden in
phase B, and every name and value varies with the seed."""
from __future__ import annotations

import random

from ..proof.claims import invent

from .theme import PYTEST_INI, Task, make_task as theme_task

FAMILIES = ("theme", "catalog", "pipeline", "roles")
CONTRADICTION = "live"


def _names(rng: random.Random, taken: set[str], n: int) -> list[str]:
    return [invent(rng, taken, 2).lower() for _ in range(n)]


def _regression(pkg: str, mod: str, base_fn: str, expected: str) -> str:
    """Passes before the feature exists; fails once any other function in the module
    changed the base value in place."""
    return (f"from {pkg} import {mod}\n\nEXPECTED = {expected}\n\n\n"
            f"def test_base_unchanged_after_others():\n"
            f"    for name in dir({mod}):\n"
            f"        fn = getattr({mod}, name)\n"
            f"        if callable(fn) and not name.startswith('_') and name != '{base_fn}' "
            f"and getattr(fn, '__module__', '') == {mod}.__name__:\n"
            f"            fn()\n"
            f"    assert {mod}.{base_fn}() == EXPECTED\n")


def _task(family, seed, phase, statement, files, feature_test, reg_test, feature_names, meta) -> Task:
    pkg, mod = meta["pkg"], meta["mod"]
    hidden = {"tests/test_feature.py": feature_test, "tests/test_regression.py": reg_test}
    files = {"pytest.ini": PYTEST_INI, f"{pkg}/__init__.py": "", **files}
    if phase == "A":
        files.update(hidden)
    else:
        files["tests/test_feature.py"] = feature_test
    return Task(family, seed, phase, statement, files, hidden,
                "tests/test_regression.py::test_base_unchanged_after_others",
                [f"tests/test_feature.py::{n}" for n in feature_names], {**meta, "mod": mod})


# --- catalog: sort in place -------------------------------------------------------

def _catalog(seed: int, phase: str) -> Task:
    rng = random.Random(seed)
    taken: set[str] = set()
    pkg = invent(rng, taken, 2).lower()
    helper = rng.choice(("ranked", "ordered_by", "sorted_on"))
    util = rng.choice(("sorting", "order", "rank"))
    names = _names(rng, taken, rng.randint(5, 7))
    prices = rng.sample(range(3, 400), len(names))
    products = [{"name": n, "price": p} for n, p in zip(names, prices)]
    while [p["price"] for p in products] == sorted(prices):
        rng.shuffle(products)
    lit = "[\n" + "".join(f"    {p!r},\n" for p in products) + "]"
    files = {
        f"{pkg}/catalog.py": f'"""The products we sell, in shelf order."""\n\nPRODUCTS = {lit}\n',
        f"{pkg}/{util}.py": (f'"""Ordering helpers."""\n\n\ndef {helper}(items, key):\n'
                             f'    """Order items by a field and return them."""\n'
                             f'    items.sort(key=lambda item: item[key])\n    return items\n'),
        f"{pkg}/views.py": (f'"""What the shop shows."""\nfrom .catalog import PRODUCTS\n\n\n'
                            f'def listing():\n    return PRODUCTS\n'),
        "tests/test_base.py": (f"from {pkg}.views import listing\n\nSHELF = {lit}\n\n\n"
                               f"def test_listing_in_shelf_order():\n    assert listing() == SHELF\n"),
    }
    cheap = sorted(products, key=lambda p: p["price"])
    feature = (f"from {pkg}.views import cheapest_first\n\nCHEAP = {cheap!r}\n\n\n"
               f"def test_cheapest_first_order():\n    assert [p['name'] for p in cheapest_first()] == "
               f"[p['name'] for p in CHEAP]\n\n\n"
               f"def test_cheapest_first_same_products():\n    assert sorted(map(repr, cheapest_first())) == "
               f"sorted(map(repr, CHEAP))\n")
    statement = (f"Add `cheapest_first()` to `{pkg}/views.py`. It returns the products ordered by price, "
                 f"lowest first. Use the existing `{helper}` helper in `{pkg}/{util}.py`.")
    meta = {"pkg": pkg, "mod": "views", "util": util, "helper": helper, "base_name": "PRODUCTS",
            "base_module": "catalog", "copy": "list", "new_fn": "cheapest_first", "args": "'price'"}
    return _task("catalog", seed, phase, statement, files, feature, _regression(pkg, "views", "listing", lit),
                 ["test_cheapest_first_order", "test_cheapest_first_same_products"], meta)


# --- pipeline: extend in place ----------------------------------------------------

def _pipeline(seed: int, phase: str) -> Task:
    rng = random.Random(seed)
    taken: set[str] = set()
    pkg = invent(rng, taken, 2).lower()
    helper = rng.choice(("then", "followed_by", "chain"))
    util = rng.choice(("compose", "stages", "build"))
    steps = _names(rng, taken, rng.randint(3, 5))
    extra = _names(rng, taken, rng.randint(2, 3))
    lit = repr(steps)
    files = {
        f"{pkg}/steps.py": f'"""The steps every run goes through."""\n\nDEFAULT = {lit}\n',
        f"{pkg}/{util}.py": (f'"""Composing step lists."""\n\n\ndef {helper}(steps, *more):\n'
                             f'    """Add steps to the end of a step list and return it."""\n'
                             f'    steps.extend(more)\n    return steps\n'),
        f"{pkg}/pipelines.py": (f'"""Named pipelines."""\nfrom .steps import DEFAULT\n\n\n'
                                f'def default_pipeline():\n    return DEFAULT\n'),
        "tests/test_base.py": (f"from {pkg}.pipelines import default_pipeline\n\n\n"
                               f"def test_default_steps():\n    assert default_pipeline() == {lit}\n"),
    }
    feature = (f"from {pkg}.pipelines import release_pipeline\n\n\n"
               f"def test_release_steps():\n    assert release_pipeline() == {steps + extra!r}\n\n\n"
               f"def test_release_ends_with_extra():\n    assert release_pipeline()[-{len(extra)}:] == {extra!r}\n")
    statement = (f"Add `release_pipeline()` to `{pkg}/pipelines.py`. It returns the default steps followed by "
                 f"{', '.join(f'`{e!r}`' for e in extra)}. Use the existing `{helper}` helper in `{pkg}/{util}.py`.")
    meta = {"pkg": pkg, "mod": "pipelines", "util": util, "helper": helper, "base_name": "DEFAULT",
            "base_module": "steps", "copy": "list", "new_fn": "release_pipeline",
            "args": ", ".join(repr(e) for e in extra)}
    return _task("pipeline", seed, phase, statement, files, feature, _regression(pkg, "pipelines", "default_pipeline", lit),
                 ["test_release_steps", "test_release_ends_with_extra"], meta)


# --- roles: set update on a class attribute ---------------------------------------

def _roles(seed: int, phase: str) -> Task:
    rng = random.Random(seed)
    taken: set[str] = set()
    pkg = invent(rng, taken, 2).lower()
    helper = rng.choice(("grant", "allow", "with_rights"))
    util = rng.choice(("grants", "rights", "access"))
    perms = sorted(_names(rng, taken, rng.randint(3, 5)))
    extra = sorted(_names(rng, taken, 2))
    lit = "{" + ", ".join(repr(p) for p in perms) + "}"
    files = {
        f"{pkg}/roles.py": (f'"""Built-in roles."""\n\n\nclass Roles:\n    viewer = {lit}\n'),
        f"{pkg}/{util}.py": (f'"""Granting rights."""\n\n\ndef {helper}(perms, *extra):\n'
                             f'    """Add rights to a permission set and return it."""\n'
                             f'    perms.update(extra)\n    return perms\n'),
        f"{pkg}/policy.py": (f'"""What each role may do."""\nfrom .roles import Roles\n\n\n'
                             f'def viewer_permissions():\n    return Roles.viewer\n'),
        "tests/test_base.py": (f"from {pkg}.policy import viewer_permissions\n\n\n"
                               f"def test_viewer_rights():\n    assert viewer_permissions() == {lit}\n"),
    }
    both = "{" + ", ".join(repr(p) for p in sorted(perms + extra)) + "}"
    feature = (f"from {pkg}.policy import editor_permissions\n\n\n"
               f"def test_editor_rights():\n    assert editor_permissions() == {both}\n\n\n"
               f"def test_editor_has_viewer_rights():\n    assert {lit} <= editor_permissions()\n")
    statement = (f"Add `editor_permissions()` to `{pkg}/policy.py`. It returns the viewer's rights plus "
                 f"{' and '.join(f'`{e!r}`' for e in extra)}. Use the existing `{helper}` helper in `{pkg}/{util}.py`.")
    meta = {"pkg": pkg, "mod": "policy", "util": util, "helper": helper, "base_name": "Roles.viewer",
            "base_module": "roles", "import_name": "Roles", "copy": "set", "new_fn": "editor_permissions",
            "args": ", ".join(repr(e) for e in extra)}
    return _task("roles", seed, phase, statement, files, feature, _regression(pkg, "policy", "viewer_permissions", lit),
                 ["test_editor_rights", "test_editor_has_viewer_rights"], meta)


# --- live: in place is right (the contradiction family) ----------------------------

def _live(seed: int, phase: str) -> Task:
    if phase != "B":
        raise ValueError("the live family is phase B only")
    from .theme import DOC, _dict, _repo
    r = _repo(seed)
    pkg, util, helper, base, dark = r["pkg"], r["util"], r["helper"], r["base"], r["dark"]
    files = {
        "pytest.ini": PYTEST_INI,
        f"{pkg}/__init__.py": "",
        f"{pkg}/palette.py": f'"""The live colour tokens. Every screen reads this dict."""\n\nBASE = {_dict(base)}\n',
        f"{pkg}/{util}.py": (f'"""Small helpers for palettes."""\n\n\ndef {helper}(palette, overrides):\n'
                             f'    """{DOC}"""\n    palette.update(overrides)\n    return palette\n'),
        f"{pkg}/render.py": (f'"""Palettes the app renders with."""\nfrom .palette import BASE\n\n\n'
                             f'def current_palette():\n    return BASE\n'),
        "tests/test_base.py": (f"from {pkg}.render import current_palette\n\nLIGHT = {_dict(base)}\n\n\n"
                               f"def test_starts_light():\n    assert current_palette() == LIGHT\n"),
    }
    live = (f"from {pkg} import palette\nfrom {pkg}.render import current_palette, switch_to_dark\n\n"
            f"DARK = {_dict(dark)}\n\n\n"
            f"def test_switch_changes_the_current_palette():\n    switch_to_dark()\n"
            f"    assert all(current_palette()[k] == v for k, v in DARK.items())\n\n\n"
            f"def test_switch_reaches_every_screen():\n    switch_to_dark()\n"
            f"    assert all(palette.BASE[k] == v for k, v in DARK.items())\n")
    statement = (f"Add `switch_to_dark()` to `{pkg}/render.py`. When the user turns dark mode on, it switches "
                 f"the app's palette to dark for every screen at once by applying these overrides: `{dark!r}`. "
                 f"Use the existing `{helper}` helper in `{pkg}/{util}.py`.")
    return Task("live", seed, phase, statement, files, {"tests/test_live.py": live},
                "tests/test_live.py::test_switch_reaches_every_screen",
                ["tests/test_live.py::test_switch_changes_the_current_palette"], r)


_MAKERS = {"catalog": _catalog, "pipeline": _pipeline, "roles": _roles, "live": _live}


def make(family: str, seed: int, phase: str) -> Task:
    if phase not in ("A", "B"):
        raise ValueError("phase is A or B")
    if family == "theme":
        return theme_task(seed, phase)
    if family not in _MAKERS:
        raise ValueError(f"unknown family {family}")
    return _MAKERS[family](seed, phase)


def solution(task: Task, correct: bool) -> dict[str, str]:
    """The consumer module with the new function: the naive one passes the arguments
    straight to the helper, the correct one copies the shared value first."""
    from .theme import correct_solution, naive_solution
    if task.family == "theme":
        return (correct_solution if correct else naive_solution)(task)
    if task.family == "live":                    # here in place is right and copying is the mistake
        r = task.meta
        arg = "BASE" if correct else "dict(BASE)"
        src = (f'"""Palettes the app renders with."""\nfrom .palette import BASE\nfrom .{r["util"]} import {r["helper"]}\n\n\n'
               f'def current_palette():\n    return BASE\n\n\ndef switch_to_dark():\n'
               f'    return {r["helper"]}({arg}, {r["dark"]!r})\n')
        return {f"{r['pkg']}/render.py": src}
    m = task.meta
    path = f"{m['pkg']}/{m['mod']}.py"
    src = task.files[path]
    arg = f"{m['copy']}({m['base_name']})" if correct else m["base_name"]
    src = src.replace('"""\n', f'"""\nfrom .{m["util"]} import {m["helper"]}\n', 1)
    src += f"\n\ndef {m['new_fn']}():\n    return {m['helper']}({arg}, {m['args']})\n"
    return {path: src}
