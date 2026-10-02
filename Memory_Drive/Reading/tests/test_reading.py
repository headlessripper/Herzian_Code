from Memory_Drive.GraphMemory import GraphMemory
from Memory_Drive.Reading import Grounder, LibrarySource, ReadingLedger, ReadingOrgan
from Memory_Drive.Reading.grounder import GroundResult
from Executive_Drive.Workspace.workspace import GlobalWorkspace


class StubGrounder:
    def __init__(self, fail_on=()):
        self.seen, self.fail_on = [], set(fail_on)

    def ground(self, passage, title):
        self.seen.append(passage)
        if passage in self.fail_on:
            raise RuntimeError("boom")
        return GroundResult(["x"], [f"fact from {passage[:10]}"])


def _organ(tmp_path, grounder, **docs):
    lib = tmp_path / "library"
    lib.mkdir()
    for name, text in docs.items():
        (lib / name.replace("_", ".")).write_text(text, encoding="utf-8")
    return ReadingOrgan(LibrarySource(str(lib)), ReadingLedger(str(tmp_path / "r.sqlite")), grounder)


def test_reads_n_passages_and_resumes(tmp_path):
    paras = "\n\n".join(f"Paragraph {i}. " + "word " * 250 for i in range(3))   # 3 passages
    organ = _organ(tmp_path, StubGrounder(), book_md=paras)
    assert organ.read(2)["passages"] == 2
    r = organ.read(5)
    assert r["passages"] == 1 and r["items_done"] == ["book"]
    assert organ.read(5)["passages"] == 0                        # nothing left


def test_a_raising_grounder_counts_as_failure_not_crash(tmp_path):
    organ = _organ(tmp_path, StubGrounder(fail_on={"Only line."}), a_txt="Only line.")
    r1, r2 = organ.read(1), organ.read(1)
    assert (r1["failed"], r2["failed"]) == (1, 1)
    assert organ.ledger.status("a.txt") == "done"                # skipped after 2 tries


def test_unreadable_file_is_skipped(tmp_path, monkeypatch):
    organ = _organ(tmp_path, StubGrounder(), bad_txt="x")

    def locked(item):
        raise OSError("locked")
    monkeypatch.setattr(organ.source, "text", locked)
    assert organ.read(3)["passages"] == 0
    assert organ.ledger.status("bad.txt") == "reading"           # maybe temporary: tried again later
    organ.read(3), organ.read(3)
    assert organ.ledger.status("bad.txt") == "skipped"           # skipped after repeated failures


def test_books_take_turns(tmp_path):
    two = lambda tag: "\n\n".join(f"{tag} paragraph {i}. " + "word " * 250 for i in range(3))
    g = StubGrounder()
    organ = _organ(tmp_path, g, a_md=two("Alpha"), b_md=two("Beta"))
    organ.read(4)
    firsts = [p.split()[0] for p in g.seen]
    assert firsts == ["Alpha", "Beta", "Alpha", "Beta"]


def test_a_book_is_opened_once(tmp_path, monkeypatch):
    paras = "\n\n".join(f"Paragraph {i}. " + "word " * 250 for i in range(4))
    lib = tmp_path / "library"
    lib.mkdir()
    (lib / "book.md").write_text(paras, encoding="utf-8")
    calls = []
    src = LibrarySource(str(lib))
    real = src.text
    monkeypatch.setattr(src, "text", lambda item: calls.append(item.id) or real(item))
    organ = ReadingOrgan(src, ReadingLedger(str(tmp_path / "r.sqlite")), StubGrounder(),
                         cache_dir=str(tmp_path / "cache"))
    organ.read(1), organ.read(1)
    assert calls == ["book.md"]                                   # opened once, then remembered
    fresh = ReadingOrgan(src, organ.ledger, StubGrounder(), cache_dir=str(tmp_path / "cache"))
    fresh.read(1)
    assert calls == ["book.md"]                                   # and cached across restarts


class VeloriaCortex:
    def json(self, prompt, system=None, **kw):
        return {"concepts": ["veloria", "capital city"],
                "facts": ["The capital of Veloria is Marnhollow."]}

    def ask(self, prompt, system=None, **kw):
        return "noted"


class Appraiser:
    def appraise(self, *a, **k):
        from Executive_Drive.Workspace.appraisal import Appraisal
        return Appraisal(intent="question", concepts=["veloria"])

    def relevance(self, *a):
        return 0.0


def test_what_alpha_read_is_recalled_later(tmp_path):
    mem = GraphMemory(str(tmp_path / "m.sqlite"))
    organ = _organ(tmp_path, Grounder(VeloriaCortex(), mem),
                   atlas_md="Veloria is an island. Its capital is Marnhollow.")
    assert organ.read(4)["facts"] == 1
    ws = GlobalWorkspace(llm=VeloriaCortex(), memory=mem, appraiser=Appraiser())
    recalled = ws._recall_concepts("What is the capital of Veloria?")
    assert "The capital of Veloria is Marnhollow." in recalled
    assert mem.storage.meta_for(recalled)["The capital of Veloria is Marnhollow."]["origin"] == "atlas"
    mem.close()


def test_prepare_opens_books_ahead_so_reading_is_instant(tmp_path, monkeypatch):
    paras = "\n\n".join(f"Paragraph {i}. " + "word " * 250 for i in range(2))
    organ = _organ(tmp_path, StubGrounder(), a_md=paras, b_md=paras)
    calls = []
    real = organ.source.text
    monkeypatch.setattr(organ.source, "text", lambda item: calls.append(item.id) or real(item))
    organ.prepare()
    assert sorted(calls) == ["a.md", "b.md"]
    organ.read(4)
    assert sorted(calls) == ["a.md", "b.md"]                      # reading opened nothing new
