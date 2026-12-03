"""The GPU broker (herzian/gpu.py): helpers on the GPU when it has room and they are worth it, never thrashing."""
from herzian import gpu
from herzian.gpu import GpuBroker


class Clock:
    def __init__(self):
        self.t = 1000.0

    def __call__(self):
        return self.t


def broker(free_mb, clock=None):
    vram = {"free": free_mb}
    b = GpuBroker(probe=lambda: dict(vram, name="test gpu", total=8000) if vram["free"] is not None else None,
                  clock=clock or Clock())
    moves = []
    return b, vram, moves


def add(b, moves, name, need, cpu_ms, gpu_ms, rate):
    b.register(name, need, lambda d, n=name: moves.append((n, d)), cpu_ms, gpu_ms, rate)


def test_no_gpu_keeps_everything_on_the_cpu():
    b, vram, moves = broker(None)
    add(b, moves, "embed", 900, 120, 20, 3.0)
    assert b.place() == {"embed": "cpu"}
    assert moves == []


def test_force_cpu(monkeypatch):
    monkeypatch.setattr(gpu, "FORCE_CPU", True)
    b, vram, moves = broker(8000)
    add(b, moves, "embed", 900, 120, 20, 3.0)
    assert b.place() == {"embed": "cpu"}


def test_boot_places_the_most_valuable_set_that_fits():
    b, vram, moves = broker(2000 + gpu.MARGIN_MB)
    add(b, moves, "embed", 900, 120, 20, 3.0)        # saves 300 ms/min
    add(b, moves, "chat", 800, 1500, 250, 1.0)       # saves 1250 ms/min
    add(b, moves, "reasoner", 1100, 20000, 3000, 0.2)  # saves 3400 ms/min
    placed = b.place()
    assert placed["reasoner"] == "gpu" and placed["chat"] == "gpu" and placed["embed"] == "cpu"


def test_demand_promotes_a_helper_and_the_cost_of_moving_stops_thrash():
    clock = Clock()
    b, vram, moves = broker(1000 + gpu.MARGIN_MB, clock)
    add(b, moves, "chat", 900, 1500, 250, 0.5)
    add(b, moves, "vision", 900, 4000, 500, 0.0)
    b.place()
    assert b.devices() == {"chat": "gpu", "vision": "cpu"}
    vram["free"] = 100 + gpu.MARGIN_MB                 # chat now holds 900
    clock.t += gpu.MIN_STAY_S + 1
    b.touch("vision", 4000)                            # one use is not worth a swap
    assert b.rebalance() == {"chat": "gpu", "vision": "cpu"}
    for _ in range(20):                                # a burst of images: now it is
        b.touch("vision", 4000)
    assert b.rebalance() == {"chat": "cpu", "vision": "gpu"}
    assert moves[-2:] == [("chat", "cpu"), ("vision", "gpu")]
    n = len(moves)
    b.touch("chat", 1500)                              # within the stay time nothing moves back
    b.rebalance()
    assert len(moves) == n


def test_make_room_moves_the_least_valuable_first():
    b, vram, moves = broker(3000 + gpu.MARGIN_MB)
    add(b, moves, "embed", 900, 120, 20, 3.0)
    add(b, moves, "reasoner", 1100, 20000, 3000, 0.2)
    b.place()
    assert b.devices() == {"embed": "gpu", "reasoner": "gpu"}
    vram["free"] = 1000
    freed = b.make_room(1800)
    assert freed == 900 and b.devices() == {"embed": "cpu", "reasoner": "gpu"}


def test_vram_pressure_from_another_program_pushes_helpers_down():
    clock = Clock()
    b, vram, moves = broker(1000 + gpu.MARGIN_MB, clock)
    add(b, moves, "chat", 900, 1500, 250, 1.0)
    b.place()
    assert b.devices() == {"chat": "gpu"}
    clock.t += gpu.MIN_STAY_S + 1
    vram["free"] = 0                                   # a game took the VRAM
    assert b.rebalance() == {"chat": "cpu"}


def test_a_failed_move_leaves_the_helper_where_it_was():
    b, vram, moves = broker(4000)

    def boom(d):
        raise RuntimeError("no CUDA")
    b.register("voice-hear", 900, boom, 2500, 500, 5.0)
    assert b.place() == {"voice-hear": "cpu"}
    assert "failed" in b.status()["moves"][-1]["why"]


def test_hints_count_as_demand_for_a_while():
    clock = Clock()
    b, vram, moves = broker(1000 + gpu.MARGIN_MB, clock)
    add(b, moves, "voice-hear", 900, 2500, 500, 0.0)
    b.place()
    assert b.devices() == {"voice-hear": "cpu"}
    clock.t += gpu.MIN_STAY_S + 1
    b.hint("voice-hear", 8)
    assert b.rebalance() == {"voice-hear": "gpu"}


def test_measured_latency_replaces_the_prior():
    b, vram, moves = broker(None)
    add(b, moves, "embed", 900, 120, 20, 3.0)
    b.touch("embed", 400)
    assert b.helpers["embed"].cpu_ms == 400
    b.touch("embed", 100)
    assert 300 < b.helpers["embed"].cpu_ms < 400
