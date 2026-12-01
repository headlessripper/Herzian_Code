"""A vision cortex sees images mid-task: view_image puts the picture in front of it on the next step."""
from Alpha_Code.core.process import Mind, ObjectiveProcess, Organs
from Alpha_Code.organs.memory import EpisodeStore
from Alpha_Code.organs.plasticity import LessonStore

from .conftest import FakeCortex, FakeInternal, emb, reply, write
from Alpha_Code.instruments.permissions import PermissionGate


def _png(path):
    from PIL import Image
    Image.new("RGB", (8, 8), (200, 30, 30)).save(path)


def test_view_image_shows_the_picture_to_the_cortex_and_keeps_only_the_newest(tmp_path):
    ws = write(tmp_path / "repo", {"a.py": "x = 1\n"})
    for n in ("one", "two", "three"):
        _png(tmp_path / "repo" / f"{n}.png")
    f = FakeCortex([reply("", [("view_image", {"path": "one.png"})]), reply("", [("view_image", {"path": "two.png"})]),
                    reply("", [("view_image", {"path": "three.png"})]), reply("it is red")])
    p = ObjectiveProcess("What colour is the picture?", ws, f, FakeInternal(),
                         Mind(LessonStore(str(tmp_path / "l.json"), emb()), EpisodeStore(str(tmp_path / "e.jsonl"), emb())),
                         recall="none", learn=False, organs=Organs(), tests=False,
                         gate=PermissionGate.open_for(str(ws.root)))
    p.run()
    last = f.seen[3]
    imgs = [m for m in last if isinstance(m.get("content"), list) and any(x.get("type") == "image_url" for x in m["content"])]
    assert len(imgs) == 2                                        # the newest two stay, the oldest became a note
    assert imgs[-1]["content"][1]["image_url"]["url"].startswith("data:image/")
    assert any("dropped to save context" in str(m.get("content")) for m in last)


def test_view_image_refuses_what_is_not_an_image(tmp_path):
    from Alpha_Code.instruments.tools import ToolContext, Workspace, t_view_image
    ws = write(tmp_path / "repo", {"a.py": "x = 1\n"})
    assert t_view_image(ToolContext(Workspace(str(tmp_path / "repo")), None, None), "a.py").startswith("error")


def test_ask_for_picture_puts_the_persons_photo_in_front_of_the_cortex(tmp_path):
    ws = write(tmp_path / "repo", {"a.py": "x = 1\n"})
    photo = tmp_path / "cam.png"
    _png(photo)
    asked = []
    f = FakeCortex([reply("", [("ask_for_picture", {"kind": "camera", "why": "show me the board"})]), reply("it is red")])
    p = ObjectiveProcess("What colour is the board?", ws, f, FakeInternal(),
                         Mind(LessonStore(str(tmp_path / "l.json"), emb()), EpisodeStore(str(tmp_path / "e.jsonl"), emb())),
                         recall="none", learn=False, organs=Organs(), tests=False,
                         gate=PermissionGate.open_for(str(ws.root)))
    p.ask_picture = lambda kind, why: asked.append((kind, why)) or str(photo)
    p.run()
    assert asked == [("camera", "show me the board")]
    assert any(isinstance(m.get("content"), list) and any(x.get("type") == "image_url" for x in m["content"]) for m in f.seen[1])


def test_ask_for_picture_without_anyone_there_says_so(tmp_path):
    ws = write(tmp_path / "repo", {"a.py": "x = 1\n"})
    f = FakeCortex([reply("", [("ask_for_picture", {"why": "the error"})]), reply("ok")])
    p = ObjectiveProcess("Look", ws, f, FakeInternal(),
                         Mind(LessonStore(str(tmp_path / "l.json"), emb()), EpisodeStore(str(tmp_path / "e.jsonl"), emb())),
                         recall="none", learn=False, organs=Organs(), tests=False,
                         gate=PermissionGate.open_for(str(ws.root)))
    p.run()
    assert any("No one is here" in str(m.get("content")) for m in f.seen[1])
