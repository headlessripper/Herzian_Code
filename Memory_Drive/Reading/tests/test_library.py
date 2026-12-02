from Memory_Drive.Reading.library import ReadingLedger
from Memory_Drive.Reading.sources import LibrarySource, SourceItem


def test_library_lists_allowed_files_with_fingerprints(tmp_path):
    (tmp_path / "a.md").write_text("alpha", encoding="utf-8")
    (tmp_path / "sub").mkdir()
    (tmp_path / "sub" / "b.txt").write_text("beta", encoding="utf-8")
    (tmp_path / "c.exe").write_bytes(b"no")
    src = LibrarySource(str(tmp_path))
    items = src.items()
    assert [i.id for i in items] == ["a.md", "sub/b.txt"]
    assert items[0].title == "a" and items[0].fingerprint
    assert src.text(items[1]) == "beta"
    (tmp_path / "a.md").write_text("alpha, edited", encoding="utf-8")
    assert src.items()[0].fingerprint != items[0].fingerprint     # a change means read it again


def test_missing_folder_has_no_items(tmp_path):
    assert LibrarySource(str(tmp_path / "nope")).items() == []


def _item(i="a.md", fp="1"):
    return SourceItem(i, i.split(".")[0], fp)


def test_new_item_starts_at_zero_and_resumes(tmp_path):
    led = ReadingLedger(str(tmp_path / "r.sqlite"))
    assert led.sync([_item()]) == [_item()]
    assert led.position("a.md") == 0
    led.set_length("a.md", 3)
    led.mark_done("a.md", 0)
    led.close()
    led = ReadingLedger(str(tmp_path / "r.sqlite"))           # survives a restart
    assert led.position("a.md") == 1 and led.status("a.md") == "reading"
    led.close()


def test_finishing_marks_done_and_drops_from_work(tmp_path):
    led = ReadingLedger(str(tmp_path / "r.sqlite"))
    led.sync([_item()])
    led.set_length("a.md", 1)
    led.mark_done("a.md", 0)
    assert led.status("a.md") == "done"
    assert led.sync([_item()]) == []
    led.close()


def test_changed_file_is_reread_from_the_start(tmp_path):
    led = ReadingLedger(str(tmp_path / "r.sqlite"))
    led.sync([_item(fp="1")])
    led.set_length("a.md", 1)
    led.mark_done("a.md", 0)
    assert led.sync([_item(fp="2")]) == [_item(fp="2")]
    assert led.position("a.md") == 0 and led.status("a.md") == "reading"
    led.close()


def test_repeated_failure_skips_the_passage(tmp_path):
    led = ReadingLedger(str(tmp_path / "r.sqlite"))
    led.sync([_item()])
    led.set_length("a.md", 2)
    led.mark_failed("a.md", 0)
    assert led.position("a.md") == 0                          # one more try
    led.mark_failed("a.md", 0)
    assert led.position("a.md") == 1                          # skipped
    led.close()


def test_empty_and_unreadable_items_leave_the_queue(tmp_path):
    led = ReadingLedger(str(tmp_path / "r.sqlite"))
    led.sync([_item("a.md"), _item("b.md")])
    led.set_length("a.md", 0)
    led.mark_unreadable("b.md")
    assert led.status("b.md") == "reading"                          # perhaps temporary
    from Memory_Drive.Reading.library import OPEN_TRIES
    for _ in range(OPEN_TRIES - 1):
        led.mark_unreadable("b.md")
    assert led.status("a.md") == "done" and led.status("b.md") == "skipped"
    assert led.sync([_item("a.md"), _item("b.md")]) == []
    assert {r["id"] for r in led.rows()} == {"a.md", "b.md"}
    led.close()


def test_unfinished_items_come_least_recently_read_first(tmp_path):
    led = ReadingLedger(str(tmp_path / "r.sqlite"))
    led.sync([_item("a.md"), _item("b.md")])
    led.set_length("a.md", 5)
    led.mark_done("a.md", 0)                                  # a was just read
    assert [i.id for i in led.sync([_item("a.md"), _item("b.md")])] == ["b.md", "a.md"]
    led.close()


def test_a_same_size_same_time_replacement_is_still_noticed(tmp_path):
    import os
    from Memory_Drive.Reading.sources import LibrarySource
    p = tmp_path / "a.txt"
    p.write_text("cats are mammals", encoding="utf-8")
    st = os.stat(p)
    before = LibrarySource(str(tmp_path)).items()[0].fingerprint
    p.write_text("dogs are mammals", encoding="utf-8")            # same length
    os.utime(p, ns=(st.st_atime_ns, st.st_mtime_ns))             # same timestamp
    after = LibrarySource(str(tmp_path)).items()[0].fingerprint
    assert before != after and after.startswith("r")
