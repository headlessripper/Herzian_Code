import json
from tools.quarantine_state import is_corrupt, clean_autobiography


def test_detects_garbage_text():
    assert is_corrupt("=2\n(the. . . The  is also a\n  - theifoot is a") is True
    assert is_corrupt("I have learned about black holes and gravity.") is False
    # Real prose with numbers/dates/symbols must NOT be misclassified as corrupt.
    assert is_corrupt("On 2024-05-01, I learned about relativity: E=mc^2.") is False


def test_clean_autobiography_drops_corrupt_keeps_good(tmp_path):
    p = tmp_path / "auto.json"
    p.write_text(json.dumps({"chapters": [
        {"text": "I explored black holes with the user.", "created": 1.0},
        {"text": "=2\n(the. . . The is also a\n###", "created": 2.0},
    ]}), encoding="utf-8")
    kept = clean_autobiography(str(p))
    assert kept == 1                                # one good chapter kept
    data = json.loads(p.read_text(encoding="utf-8"))
    assert len(data["chapters"]) == 1 and "black holes" in data["chapters"][0]["text"]
