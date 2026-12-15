"""Attachments: what the person gives Alpha to look at. Images reach a vision model as images (and a model that
refuses them still gets the words); documents, sheets, slides, code and folders are read to text."""
import base64
import io
import zipfile

import pytest

from herzian.instruments import attachments as A
from herzian.instruments.cortex import Cortex, CortexError, CortexReply, _to_anthropic, _merge_roles


def png(tmp_path, name="shot.png", size=(40, 30)):
    from PIL import Image
    p = tmp_path / name
    Image.new("RGB", size, (200, 30, 30)).save(p)
    return str(p)


def docx(tmp_path):
    p = tmp_path / "brief.docx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("word/document.xml", '<w:document><w:body><w:p><w:r><w:t>Ship the parser</w:t></w:r></w:p>'
                                        '<w:p><w:r><w:t>by Friday &amp; test it</w:t></w:r></w:p></w:body></w:document>')
    return str(p)


def xlsx(tmp_path):
    p = tmp_path / "data.xlsx"
    with zipfile.ZipFile(p, "w") as z:
        z.writestr("xl/sharedStrings.xml", "<sst><si><t>name</t></si><si><t>ada</t></si></sst>")
        z.writestr("xl/worksheets/sheet1.xml", '<worksheet><sheetData><row><c t="s"><v>0</v></c><c><v>1</v></c></row>'
                                               '<row><c t="s"><v>1</v></c><c><v>36</v></c></row></sheetData></worksheet>')
    return str(p)


def test_each_kind_is_read_the_way_a_person_would(tmp_path):
    code = tmp_path / "parse.py"
    code.write_text("def parse(s):\n    return s.split(',')\n")
    folder = tmp_path / "proj"
    (folder / "src").mkdir(parents=True)
    (folder / "src" / "a.py").write_text("x = 1")
    blob = tmp_path / "data.bin"
    blob.write_bytes(b"\x00\x01\x02" * 100)
    d = A.digest([str(code), docx(tmp_path), xlsx(tmp_path), str(folder), str(blob), png(tmp_path), str(tmp_path / "gone.txt")])
    t = d.text
    assert "def parse(s)" in t and "```py" in t
    assert "Ship the parser" in t and "by Friday & test it" in t
    assert "name\t1" in t and "ada\t36" in t
    assert "src" in t and "a.py" in t
    assert "binary file" in t and "not found" in t
    assert len(d.images) == 1 and d.images[0]["image_url"]["url"].startswith("data:image/png;base64,")
    assert [i["kind"] for i in d.items] == ["text", "document", "document", "folder", "file", "image", "missing"]


def test_big_images_are_scaled_and_a_blind_model_is_told(tmp_path):
    from PIL import Image
    big = png(tmp_path, "big.png", (4000, 1000))
    url = A.digest([big]).images[0]["image_url"]["url"]
    im = Image.open(io.BytesIO(base64.b64decode(url.split(",")[1])))
    assert max(im.size) == A.IMAGE_MAX_PX
    assert "cannot see images" in A.digest([big], vision=False).text and not A.digest([big], vision=False).images


def test_a_pasted_file_is_saved_where_it_can_be_attached(tmp_path):
    path = A.save_upload(str(tmp_path), "../../evil name?.png", "data:image/png;base64," + base64.b64encode(b"abc").decode())
    assert path.startswith(str(tmp_path)) and path.endswith("evil name_.png") and open(path, "rb").read() == b"abc"


class Picky(Cortex):
    """A model that refuses images the way llama-server does without a projector."""
    def __init__(self):
        super().__init__()
        self.seen = []

    def _chat(self, messages, tools, max_tokens, temperature):
        self.seen.append(messages)
        if A.has_images(messages):
            raise CortexError("image input is not supported - hint: provide the mmproj", down=True)
        return CortexReply("ok")


def test_a_model_without_vision_still_answers_and_knows_an_image_was_there(tmp_path):
    c = Picky()
    msg = [{"role": "user", "content": [{"type": "text", "text": "what is this?"}, *A.digest([png(tmp_path)]).images]}]
    assert c.chat(msg).content == "ok"
    assert "could not be shown" in c.seen[-1][0]["content"]


def test_image_parts_reach_anthropic_and_merge_with_text():
    url = "data:image/png;base64,QUJD"
    parts = [{"type": "text", "text": "look"}, {"type": "image_url", "image_url": {"url": url}}]
    _, out = _to_anthropic([{"role": "user", "content": parts}])
    assert out[0]["content"][1] == {"type": "image", "source": {"type": "base64", "media_type": "image/png", "data": "QUJD"}}
    merged = _merge_roles([{"role": "user", "content": "first"}, {"role": "user", "content": parts}])
    assert len(merged) == 1 and merged[0]["content"][0]["text"] == "first"


def test_a_session_message_carries_its_attachments_to_the_model(tmp_path):
    from herzian.server.session import Session
    note = tmp_path / "note.md"
    note.write_text("the cache key is the user id")
    import threading
    from types import SimpleNamespace

    s = Session.__new__(Session)              # the message path only: no backend, no model (it can see images)
    s.b = SimpleNamespace(home=str(tmp_path), cortex=lambda _id: None)
    s.id, s.cortex_id, s.stop_ev = "s-test", "", threading.Event()
    content = s._with_attachments("use this", [str(note), png(tmp_path)])
    assert isinstance(content, list) and "the cache key is the user id" in content[0]["text"]
    assert content[1]["type"] == "image_url"
    assert s._with_attachments("plain", []) == "plain"


@pytest.mark.parametrize("bad", ["not base64!!"])
def test_a_broken_upload_is_refused(tmp_path, bad):
    with pytest.raises(Exception):
        A.save_upload(str(tmp_path), "x.png", bad)


def test_a_tool_call_cut_off_at_the_token_limit_says_so_and_how_to_write_in_parts():
    from herzian.instruments.cortex import ToolCall, cut_off
    calls = cut_off([ToolCall("c1", "write_file", {}, "arguments are not valid JSON: Unterminated string")], 4096)
    assert "cut off at the 4096-token limit" in calls[0].error and "append_file" in calls[0].error
