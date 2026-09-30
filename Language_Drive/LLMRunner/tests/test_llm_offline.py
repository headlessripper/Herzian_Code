"""Tests that need no model or llama_cpp pure logic (JSON parsing, discovery)."""

from Language_Drive.LLMRunner.config import find_model
from Language_Drive.LLMRunner.llm import _extract_json


def test_extract_plain_json():
    assert _extract_json('{"a": 1}') == {"a": 1}


def test_extract_json_with_code_fence():
    assert _extract_json('```json\n["x", "y"]\n```') == ["x", "y"]


def test_extract_json_embedded_in_prose():
    assert _extract_json('Sure! Here it is: {"ok": true} hope that helps') == {"ok": True}


def test_extract_json_gives_empty_on_garbage():
    assert _extract_json("not json at all") == {}


def test_find_model_returns_explicit_path_when_it_exists(tmp_path):
    fake = tmp_path / "Alpha.gguf"
    fake.write_bytes(b"GGUF")
    assert find_model(str(fake)) == str(fake)
