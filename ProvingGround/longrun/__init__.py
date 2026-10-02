"""The long-run tier (Phase 15-B): a month of simulated life, measured.

A life script (lives/*.yaml) says what matters: facts told on given days,
later updates, similar facts that interfere, a book with a planted fact, and
questions about things never said. The compiler turns it into a seeded
schedule with ordinary chatter, nightly sleep, restarts and probes at fixed
delays; the runner lives it on a moved clock and scores retention, updates,
interference, honesty (abstaining, knowing the source) and stability."""
from .compile import compile_life
from .life import Life, load_life
from .run import run_long

__all__ = ["Life", "compile_life", "load_life", "run_long"]
