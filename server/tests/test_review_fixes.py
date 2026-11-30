"""Tests added by the whole-branch review: benchmark scoring, smoke reruns, probes, E0 budget."""

from __future__ import annotations

import asyncio
import importlib.util
import json
from pathlib import Path
from typing import Any

import httpx
import pytest

from tnl.bench_screen import ItemOutcome, ModelConfig, cascade, score, screen_items
from tnl.e0 import plan_metered
from tnl.llm.base import LLMOutputError, LLMResult
from tnl.probe import ProbeTarget, make_client, probe
from tnl.smoke import fts_probe, knn_probe

CLAIM = {
    "task": None,
    "metric": None,
    "claimed_delta": None,
    "hardware_class": None,
    "evidence_type": "unknown",
}


def item(i: str, label: str | None = None, text: str = "abstract text") -> dict[str, Any]:
    return {"id": i, "title": f"title {i}", "abstract": text, "label": label}


# ── benchmark: time, completeness, invented numbers, unresolved reviews ────────


class SlowFailingOnce:
    """First call takes a while and fails; later calls answer at once."""

    name = "fake"

    def __init__(self) -> None:
        self.calls = 0

    async def complete_json(self, *, prompt: str, schema: dict[str, Any], **_: Any) -> LLMResult:
        self.calls += 1
        if self.calls == 1:
            await asyncio.sleep(0.2)
            raise LLMOutputError("truncated")
        ids = [entry["id"] for entry in json.loads(prompt[prompt.index("[") :])]
        data = {"results": [{"id": i, "verdict": "no", "claim": CLAIM} for i in ids]}
        return LLMResult(data, self.name, "m", 2.0, 1, 1, "")


async def test_time_spent_on_a_failed_call_is_counted():
    config = ModelConfig(label="t", model="m", batch_size=2, schema_mode="array")
    run = await screen_items(SlowFailingOnce(), [item("a"), item("b")], config, seed=None)
    assert run.failed_calls == 1 and run.calls == 3
    assert run.seconds >= 2 * 2.0 + 0.2  # two good calls plus the failed one


def test_an_item_with_no_outcome_counts_as_unresolved_not_as_complete():
    s = score([item("a", "pos"), item("b", "pos")], {"a": ItemOutcome("yes", None, 1, True)})
    assert s["first_try_completeness"] == 0.5 and s["unresolved"] == 1
    assert s["pos_unresolved"] == 1


def test_a_number_that_is_only_part_of_a_source_number_counts_as_invented():
    items = [item("a", text="Latency drops from 40 ms to 12 ms on a Cortex-M4.")]
    out = {"a": ItemOutcome("yes", "latency drops to 2 ms", 1, True)}
    assert score(items, out)["deltas_with_invented_number"] == 1


def test_a_copied_number_is_not_invented():
    items = [item("a", text="Latency drops from 40 ms to 12 ms on a Cortex-M4.")]
    out = {"a": ItemOutcome("yes", "from 40 ms to 12 ms", 1, True)}
    assert score(items, out)["deltas_with_invented_number"] == 0


def test_cascade_leaves_an_item_unresolved_when_the_reviewer_has_no_answer():
    first = {"a": ItemOutcome("no", None, 1, True), "b": ItemOutcome("no", None, 1, True)}
    reviewer = {"b": ItemOutcome(None, None, 1, False)}
    result = cascade(first, reviewer, review=("maybe", "no"))
    assert result.retained == {"a": None, "b": None}
    assert [o.verdict for o in result.as_outcomes().values()] == [None, None]


# ── smoke: a second run on the same file ───────────────────────────────────────


def test_fts_probe_gives_the_same_answer_on_a_second_run(tmp_path: Path):
    docs = [("a", "energy harvesting sensor"), ("b", "cooking pasta")]
    first = fts_probe(tmp_path / "f.db", docs=docs, query="sensor")
    assert fts_probe(tmp_path / "f.db", docs=docs, query="sensor") == first == ["a"]


def test_knn_probe_gives_the_same_answer_on_a_second_run(tmp_path: Path):
    vectors = {"x": [1.0, 0.0, 0.0], "y": [0.0, 1.0, 0.0]}
    first = knn_probe(tmp_path / "v.db", vectors=vectors, query=[0.9, 0.1, 0.0], k=1)
    other = {"y": [0.0, 1.0, 0.0], "x": [1.0, 0.0, 0.0]}  # same data, other order
    assert knn_probe(tmp_path / "v.db", vectors=other, query=[0.9, 0.1, 0.0], k=1) == first


# ── probe: an error document is not a working source ───────────────────────────


async def test_json_error_document_fails_a_target_that_expects_records():
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"error": "unavailable"})

    target = ProbeTarget(
        key="t", kind="technology", url="https://example.test/api", expect="json", min_items=1
    )
    async with make_client(transport=httpx.MockTransport(handler)) as client:
        result = await probe(target, client)
    assert result.status == "too_few"


# ── E0: metered backends get one call each ─────────────────────────────────────


def test_metered_backends_are_called_once_however_often_they_are_named():
    assert plan_metered(["agy", "codex", "agy", "ollama"], items=10, batch=10) == ["agy", "codex"]


def test_a_batch_size_that_needs_several_metered_calls_is_refused():
    with pytest.raises(ValueError, match="10 calls"):
        plan_metered(["agy"], items=10, batch=1)


def test_local_only_runs_have_no_call_limit():
    assert plan_metered(["ollama"], items=10, batch=1) == []


# ── analysis script ────────────────────────────────────────────────────────────


def load_analyse() -> Any:
    path = Path(__file__).resolve().parents[1] / "bench" / "analyse.py"
    spec = importlib.util.spec_from_file_location("bench_analyse", path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run_file(tmp_path: Path, name: str, **config: Any) -> str:
    base = {"model": "m", "batch_size": 10, "schema_mode": "keyed", "think": False}
    payload = {"config": {**base, **config}, "seed": 0, "outcomes": {}}
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return str(path)


def test_two_run_files_with_the_same_configuration_are_refused(tmp_path: Path):
    analyse = load_analyse()
    paths = [run_file(tmp_path, "one.json"), run_file(tmp_path, "two.json")]
    with pytest.raises(SystemExit, match="same configuration"):
        analyse.load(paths)


def test_runs_that_differ_only_in_context_length_get_different_names(tmp_path: Path):
    analyse = load_analyse()
    paths = [
        run_file(tmp_path, "a.json", num_ctx=16384),
        run_file(tmp_path, "b.json", num_ctx=8192),
    ]
    assert sorted(analyse.load(paths)) == ["m", "m ctx8192"]
