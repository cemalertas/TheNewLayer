from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema

from tnl.e0 import SCREEN_SCHEMA, build_screen_prompt, run_e0
from tnl.llm.base import (
    LLMLimitError,
    LLMOutputError,
    LLMResult,
    LLMTimeoutError,
    LLMUnavailableError,
)

ITEMS = json.loads((Path(__file__).parent / "data" / "e0_items.json").read_text(encoding="utf-8"))


class FakeBackend:
    """Answers every item in the prompt with verdict "maybe"; can drop ids or raise."""

    def __init__(self, name: str, drop: set[str] | None = None, error: Exception | None = None):
        self.name = name
        self.drop = drop or set()
        self.error = error
        self.calls = 0
        self.prompts: list[str] = []

    async def complete_json(
        self,
        *,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        model: str | None = None,
        timeout_s: float = 300.0,
    ) -> LLMResult:
        self.calls += 1
        self.prompts.append(prompt)
        if self.error is not None:
            raise self.error
        ids = [item["id"] for item in json.loads(prompt[prompt.index("[") :])]
        claim = {
            "task": None,
            "metric": None,
            "claimed_delta": None,
            "hardware_class": None,
            "evidence_type": "unknown",
        }
        results = [{"id": i, "verdict": "maybe", "claim": claim} for i in ids if i not in self.drop]
        return LLMResult({"results": results}, self.name, "fake-1", 0.5, 100, 20, "")


def test_item_file_has_ten_recent_items_across_four_categories():
    assert len(ITEMS) == 10
    assert len({item["category"] for item in ITEMS}) >= 4
    assert all(item["abstract"] and item["title"] and item["id"] for item in ITEMS)


def test_screen_schema_accepts_a_full_answer_and_rejects_an_invented_verdict():
    claim = {
        "task": "keyword spotting",
        "metric": "power",
        "claimed_delta": "3.2x lower power than [12]",
        "hardware_class": "Cortex-M4",
        "evidence_type": "measured",
    }
    good = {"results": [{"id": "a", "verdict": "yes", "claim": claim}]}
    jsonschema.validate(good, SCREEN_SCHEMA)
    bad = {"results": [{"id": "a", "verdict": "definitely", "claim": claim}]}
    assert list(jsonschema.Draft202012Validator(SCREEN_SCHEMA).iter_errors(bad))


def test_prompt_carries_every_id_and_abstract_as_json():
    prompt = build_screen_prompt(ITEMS[:3])
    sent = json.loads(prompt[prompt.index("[") :])
    assert [s["id"] for s in sent] == [i["id"] for i in ITEMS[:3]]
    assert sent[0]["abstract"] == ITEMS[0]["abstract"]


async def test_row_per_backend_and_batch_size():
    a, b = FakeBackend("a"), FakeBackend("b")
    rows = await run_e0([a, b], ITEMS, [1, 10])
    assert [(r.backend, r.batch_size) for r in rows] == [("a", 1), ("a", 10), ("b", 1), ("b", 10)]
    assert all(r.ok and r.ids_match and r.items_returned == 10 for r in rows)
    assert rows[0].calls == 10 and rows[1].calls == 1
    assert rows[1].input_tokens == 100 and rows[0].input_tokens == 1000
    assert rows[1].verdicts[ITEMS[0]["id"]] == "maybe"


async def test_missing_id_marks_ids_match_false():
    rows = await run_e0([FakeBackend("a", drop={ITEMS[3]["id"]})], ITEMS, [10])
    assert rows[0].ok is True and rows[0].ids_match is False and rows[0].items_returned == 9


async def test_limit_error_becomes_row_and_run_continues():
    limited = FakeBackend("limited", error=LLMLimitError("usage limit"))
    healthy = FakeBackend("healthy")
    rows = await run_e0([limited, healthy], ITEMS, [10])
    assert rows[0].ok is False and rows[0].error_kind == "limit" and rows[1].ok is True


async def test_limit_stops_further_calls_to_that_backend():
    limited = FakeBackend("limited", error=LLMLimitError("usage limit"))
    rows = await run_e0([limited], ITEMS, [1, 10])
    assert limited.calls == 1  # not retried for the other items or the other batch size
    assert [r.error_kind for r in rows] == ["limit", "limit"]


async def test_unavailable_backend_is_reported_not_raised():
    rows = await run_e0([FakeBackend("x", error=LLMUnavailableError("not signed in"))], ITEMS, [10])
    assert rows[0].ok is False and rows[0].error_kind == "unavailable"
    assert "not signed in" in rows[0].error_text


async def test_output_and_timeout_errors_are_classified():
    bad = FakeBackend("bad", error=LLMOutputError("no JSON"))
    slow = FakeBackend("slow", error=LLMTimeoutError("too slow"))
    rows = await run_e0([bad, slow], ITEMS, [10])
    assert [r.error_kind for r in rows] == ["output", "timeout"]


async def test_seed_changes_item_order_inside_the_batch():
    first, second = FakeBackend("a"), FakeBackend("a")
    await run_e0([first], ITEMS, [10], seed=0)
    await run_e0([second], ITEMS, [10], seed=1)
    order = lambda p: [s["id"] for s in json.loads(p[p.index("[") :])]  # noqa: E731
    assert sorted(order(first.prompts[0])) == sorted(order(second.prompts[0]))
    assert order(first.prompts[0]) != order(second.prompts[0])


def _namespace(tmp_path: Path, backends: str) -> Any:
    import argparse

    from tnl import e0

    parser = argparse.ArgumentParser()
    e0._configure(parser)
    return parser.parse_args(["--backends", backends, "--batch", str(len(ITEMS))])


def test_e0_never_calls_claude_before_billing_is_confirmed(
    tmp_path: Path, monkeypatch: Any, capsys: Any
) -> None:
    # Final review finding 13: `tnl e0 --backends claude` called Claude with
    # claude_billing_confirmed false. The fake records any construction or call.
    from tnl import e0
    from tnl.config import Settings

    made: list[FakeBackend] = []

    def fake_claude() -> FakeBackend:
        made.append(FakeBackend("claude"))
        return made[-1]

    monkeypatch.setattr(e0, "ClaudeCLIBackend", fake_claude)
    monkeypatch.setattr(e0, "_VAR_DIR", tmp_path)
    monkeypatch.setattr(e0, "load_settings", lambda: Settings(data_dir=tmp_path), raising=False)
    assert e0._handle(_namespace(tmp_path, "claude")) == 2
    assert made == []  # not even constructed
    assert "claude_billing_confirmed" in capsys.readouterr().err

    confirmed = Settings(data_dir=tmp_path, claude_billing_confirmed=True)
    monkeypatch.setattr(e0, "load_settings", lambda: confirmed)
    assert e0._handle(_namespace(tmp_path, "claude")) == 0
    assert len(made) == 1 and made[0].calls == 1
