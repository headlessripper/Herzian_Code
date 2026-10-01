"""Phase 12-A wiring: reading teaches the predictor; sleep replays real experience."""
import threading
from types import SimpleNamespace

import numpy as np

from Core import Alpha, telemetry
from Memory_Drive.Reading import Grounder, LibrarySource, ReadingLedger, ReadingOrgan
from Memory_Drive.Reading.grounder import GroundResult


class FakeEmbedder:
    def embed(self, text):
        rng = np.random.default_rng(abs(hash(text)) % (2 ** 32))
        v = rng.normal(size=8).astype(np.float32)
        return v / np.linalg.norm(v)


class SpyPC:
    def __init__(self):
        self.aside, self.lessons, self.n_seen, self.saved = [], {"reading": 0}, 0, 0
        self.last_stats, self.last_aside_surprise = None, None

    def learn_aside(self, a, b, source="reading"):
        self.aside.append((a, b))
        self.lessons[source] = self.lessons.get(source, 0) + 1
        return 0.5

    def save(self, replay=False):
        self.saved += 1

    def heldout_skill(self):
        return None


class OkGrounder:
    def ground(self, passage, title):
        return GroundResult(["x"], ["a fact"])


def _brain(tmp_path, pc):
    b = Alpha.Brain.__new__(Alpha.Brain)
    b.mind_lock = threading.RLock()
    b.mind = SimpleNamespace(memory=SimpleNamespace(embedder=FakeEmbedder()))
    b.workspace = SimpleNamespace(predictor=pc)
    lib = tmp_path / "library"
    lib.mkdir()
    (lib / "book.md").write_text("\n\n".join(f"Paragraph {i}. " + "word " * 250 for i in range(4)),
                                 encoding="utf-8")
    b.reading = ReadingOrgan(LibrarySource(str(lib)), ReadingLedger(str(tmp_path / "r.sqlite")), OkGrounder(),
                             cache_dir=str(tmp_path / "cache"), on_passage=b._read_teaches)
    return b


def test_each_passage_read_is_a_lesson_for_the_predictor(tmp_path):
    pc = SpyPC()
    b = _brain(tmp_path, pc)
    b.reading.read(3)
    assert len(pc.aside) == 3 and pc.lessons["reading"] == 3


def test_sleep_pairs_come_from_one_conversation_and_from_what_was_read(tmp_path, monkeypatch):
    pc = SpyPC()
    b = _brain(tmp_path, pc)
    b.reading.read(3)                                       # three passages read
    turns = [{"ts": 0, "user": "hi"}, {"ts": 60, "user": "how are you"},
             {"ts": 100000, "user": "back again"}]           # the last is a new conversation
    monkeypatch.setattr(telemetry, "read", lambda kind=None, **k: turns if kind == "turn" else [])
    pairs = b._sleep_sequences()
    assert len(pairs) == 1 + 2                               # one turn pair + passages 0->1, 1->2
    assert all(a.shape == (8,) and c.shape == (8,) for a, c in pairs)
