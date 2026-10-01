"""Phase 12-C: the live mind benchmarks itself, when quiet, one check at a time."""
from ProvingGround import autobench as AB


class FakeProc:
    def __init__(self):
        self.done = False

    def poll(self):
        return 0 if self.done else None


def _bench(tmp_path=None):
    started, forks, dropped = [], [], []

    def spawn(args):
        started.append(args)
        return FakeProc()
    b = AB.AutoBench(str(tmp_path / "ab.json") if tmp_path else None, spawn=spawn,
                     make_fork=lambda n: forks.append(n) or n, drop_fork=dropped.append)
    return b, started, forks, dropped


def test_runs_due_checks_one_at_a_time_only_when_quiet():
    b, started, _, _ = _bench()
    assert b.tick(0.0 + 10 ** 6, quiet=False, mains=True, cortex=True) is None
    first = b.tick(10 ** 6, quiet=True, mains=True, cortex=True)
    assert first == "pc" and started[-1][:2] == ["--tier", "pc"] and "auto: pc" in started[-1]
    assert b.tick(10 ** 6 + 1, quiet=True, mains=True, cortex=True) is None      # one at a time
    b.proc.done = True
    assert b.tick(10 ** 6 + 2, quiet=True, mains=True, cortex=True) == "cog-organs"


def test_the_smoke_check_needs_mains_and_the_cortex_and_runs_on_a_fresh_copy():
    b, started, forks, dropped = _bench()
    b.last = {"pc": 10 ** 6, "cog-organs": 10 ** 6, "climb-C": 10 ** 6}      # cheap ones done today
    assert b.tick(10 ** 6, quiet=True, mains=False, cortex=True) is None        # on battery: wait
    assert b.tick(10 ** 6, quiet=True, mains=True, cortex=False) is None        # cortex down: wait
    assert b.tick(10 ** 6, quiet=True, mains=True, cortex=True) == "smoke"
    assert forks and "--fork" in started[-1] and forks[0] in started[-1]
    b.proc.done = True
    b.tick(10 ** 6 + 5, quiet=True, mains=True, cortex=True)
    assert dropped == forks                                                     # the copy is deleted after


def test_a_check_is_not_repeated_within_its_interval(tmp_path):
    b, started, _, _ = _bench(tmp_path)
    for _ in range(4):
        b.tick(10 ** 6, quiet=True, mains=True, cortex=True)
        b.proc.done = True
    n = len(started)
    again = AB.AutoBench(str(tmp_path / "ab.json"), spawn=lambda a: started.append(a) or FakeProc())
    assert again.tick(10 ** 6 + 3600, quiet=True, mains=True, cortex=True) is None   # remembered across restarts
    assert len(started) == n
    assert again.tick(10 ** 6 + AB.EVERY_H * 3600 + 1, quiet=True, mains=True, cortex=True) == "pc"


def test_power_and_cortex_probes_answer_without_crashing():
    assert isinstance(AB.on_mains(), bool)
    assert isinstance(AB.cortex_ok(timeout=0.5), bool)
