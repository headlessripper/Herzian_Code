"""A specialist whose model is missing downloads in the background and starts when it lands; the broker admits it."""
from herzian.gpu import GpuBroker
from herzian.models import bundled
from herzian.models.bundled import Pinned, SpecialistServers


def test_missing_specialist_downloads_then_is_ready(tmp_path, monkeypatch):
    monkeypatch.setattr(bundled, "user_models_dir", lambda: str(tmp_path))
    monkeypatch.setattr(bundled, "find", lambda name: str(tmp_path / name) if (tmp_path / name).is_file() else "")
    got = []

    def fake_fetch(p, dest, on_bytes=None, stop=None):
        on_bytes(p.size // 2)
        (tmp_path / p.file).write_bytes(b"x")
        got.append(p.file)
        return str(tmp_path / p.file)
    monkeypatch.setattr(bundled, "fetch", fake_fetch)
    sp = SpecialistServers(exe_candidates=[])
    sp.wanted_files = lambda: {"vision": ["v.gguf", "mm.gguf"], "chat": ["c.gguf"]}
    sp.status = {"vision": "no v.gguf", "chat": "started (pid 1)"}
    pins = [Pinned("r", "x", "v.gguf", "0", 100, "vision"), Pinned("r", "x", "mm.gguf", "0", 50, "vision"),
            Pinned("r", "x", "c.gguf", "0", 10, "chat")]
    ready = []
    assert sp.fetch_missing(ready.append, pins) == ["vision"]
    assert got == ["v.gguf", "mm.gguf"] and ready == ["vision"] and sp.status["vision"] == "downloaded"


def test_a_new_helper_is_admitted_to_the_gpu_only_when_it_fits():
    vram = {"free": 3000}
    b = GpuBroker(probe=lambda: dict(vram, name="t", total=8000), clock=lambda: 1000.0)
    moves = []
    b.register("vision", 600, lambda d: moves.append(d), 4000, 500, 0.5)
    assert b.admit("vision") == "gpu" and moves == ["gpu"]
    b.register("reasoner", 5000, lambda d: moves.append(d), 20000, 3000, 0.5)
    assert b.admit("reasoner") == "cpu"
