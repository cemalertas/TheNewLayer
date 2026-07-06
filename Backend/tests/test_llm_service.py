"""Tests for the LLM service's pure parts (no API calls)."""

import pytest

from app.services.llm import extract_json, pick_provider


class TestPickProvider:
    def test_auto_prefers_groq(self):
        assert pick_provider("auto", "gsk_x", "ant_x", "oai_x") == "groq"

    def test_auto_falls_back_anthropic_then_openai(self):
        assert pick_provider("auto", "", "ant_x", "oai_x") == "anthropic"
        assert pick_provider("auto", "", "", "oai_x") == "openai"

    def test_auto_no_keys_is_none(self):
        assert pick_provider("auto", "", "", "") is None

    def test_explicit_provider_honoured(self):
        assert pick_provider("openai", "gsk_x", "ant_x", "oai_x") == "openai"

    def test_explicit_provider_without_key_is_none(self):
        assert pick_provider("groq", "", "ant_x", "oai_x") is None

    def test_unknown_value_treated_as_auto(self):
        assert pick_provider("banana", "gsk_x", "", "") == "groq"

    def test_case_and_whitespace_insensitive(self):
        assert pick_provider("  GROQ ", "gsk_x", "", "") == "groq"


class TestExtractJson:
    def test_raw_json_object(self):
        assert extract_json('{"a": 1}') == {"a": 1}

    def test_raw_json_array(self):
        assert extract_json('[1, 2, 3]') == [1, 2, 3]

    def test_fenced_json_block(self):
        text = 'Here you go:\n```json\n{"domain": "AI/ML"}\n```\nHope that helps!'
        assert extract_json(text) == {"domain": "AI/ML"}

    def test_fenced_block_without_language(self):
        assert extract_json('```\n{"x": true}\n```') == {"x": True}

    def test_json_embedded_in_prose(self):
        text = 'Sure! The classification is {"tags": ["ESP32"]} as requested.'
        assert extract_json(text) == {"tags": ["ESP32"]}

    def test_array_embedded_in_prose(self):
        assert extract_json("Scores: [7, 8, 5] overall") == [7, 8, 5]

    def test_multiline_nested_json(self):
        text = '{\n  "ideas": [{"title": "X", "score": 8}]\n}'
        assert extract_json(text) == {"ideas": [{"title": "X", "score": 8}]}

    def test_no_json_raises(self):
        with pytest.raises(ValueError, match="no JSON found"):
            extract_json("I could not classify this article, sorry.")

    def test_empty_raises(self):
        with pytest.raises(ValueError):
            extract_json("")
        with pytest.raises(ValueError):
            extract_json("   ")
