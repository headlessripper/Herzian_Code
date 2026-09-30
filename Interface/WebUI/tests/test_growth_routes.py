import pytest

from Interface.WebUI import console, server


@pytest.fixture
def client(tmp_path, monkeypatch):
    import ProvingGround.forks as forks
    monkeypatch.setattr(forks, "FORKS_DIR", str(tmp_path / "forks"))
    (tmp_path / "forks" / "f1").mkdir(parents=True)
    server._brain = None
    yield server.app.test_client()
    server._brain = None


def test_grow_validates_and_starts_a_job(client, monkeypatch):
    started = {}
    monkeypatch.setattr(console, "_start_job",
                        lambda kind, fn, **meta: (started.update(kind=kind, **meta) or ("", 202)))
    assert client.post("/api/console/forks/nope/grow", json={"stages": 1}).status_code == 404
    assert client.post("/api/console/forks/f1/grow", json={"stages": 0}).status_code == 400
    assert client.post("/api/console/forks/f1/grow", json={"stages": 2, "gate": False}).status_code == 202
    assert started == {"kind": "grow", "fork": "f1", "stages": 2}


def test_curriculum_listing(client, tmp_path):
    assert client.get("/api/console/forks/f1/curriculum").get_json() == {"stages": []}
    from Executive_Drive.Curriculum import CurriculumRecord, Stage
    rec = CurriculumRecord(str(tmp_path / "forks" / "f1" / "curriculum.sqlite"))
    rec.start_stage(Stage("One", "g", ["Moon"]))
    rec.close()
    stages = client.get("/api/console/forks/f1/curriculum").get_json()["stages"]
    assert [(s["name"], s["topics"]) for s in stages] == [("One", ["Moon"])]
