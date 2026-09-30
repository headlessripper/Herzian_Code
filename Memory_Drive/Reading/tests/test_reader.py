import sys
from types import SimpleNamespace

from Memory_Drive.Reading.reader import chunk, extract


def test_short_paragraphs_pack_into_one_passage():
    assert chunk("One.\n\nTwo.\n\nThree.", limit=100) == ["One.\n\nTwo.\n\nThree."]


def test_long_paragraph_splits_on_sentences_within_limit():
    para = " ".join(f"Sentence number {i} is here." for i in range(20))
    out = chunk(para, limit=120)
    assert len(out) > 1 and all(len(p) <= 120 for p in out)
    assert all(p.rstrip().endswith(".") for p in out)          # never mid-sentence
    assert " ".join(out).split() == para.split()                 # nothing lost


def test_one_oversized_sentence_is_hard_split():
    out = chunk("x" * 250, limit=100)
    assert [len(p) for p in out] == [100, 100, 50]


def test_blank_text_has_no_passages():
    assert chunk("  \n\n \n") == []


def test_extract_reads_text_files(tmp_path):
    p = tmp_path / "a.md"
    p.write_text("# Title\n\nBody é", encoding="utf-8")
    assert extract(str(p)) == "# Title\n\nBody é"


def test_extract_reads_pdf_pages(tmp_path, monkeypatch):
    pages = [SimpleNamespace(extract_text=lambda: "Page one."),
             SimpleNamespace(extract_text=lambda: None)]
    monkeypatch.setitem(sys.modules, "pypdf",
                        SimpleNamespace(PdfReader=lambda path: SimpleNamespace(pages=pages)))
    p = tmp_path / "b.pdf"
    p.write_bytes(b"%PDF-")
    assert extract(str(p)) == "Page one.\n\n"
