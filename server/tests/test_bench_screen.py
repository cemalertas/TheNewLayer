from __future__ import annotations

import json
from typing import Any

import jsonschema
import pytest

from tnl.bench_screen import (
    ItemOutcome,
    ModelConfig,
    cascade,
    keyed_schema,
    normalise,
    score,
    screen_items,
    wilson,
)
from tnl.llm.base import LLMLimitError, LLMOutputError, LLMResult

CLAIM = {
    "task": None,
    "metric": None,
    "claimed_delta": None,
    "hardware_class": None,
    "evidence_type": "unknown",
}


def item(i: str, label: str | None = None, text: str = "abstract text", **extra: Any) -> dict:
    return {"id": i, "title": f"title {i}", "abstract": text, "label": label, **extra}


def sent_ids(prompt: str) -> list[str]:
    return [entry["id"] for entry in json.loads(prompt[prompt.index("[") :])]


class FakeBackend:
    """Answers with a fixed verdict per id. Can drop ids on the first call that includes them."""

    name = "fake"

    def __init__(
        self,
        verdicts: dict[str, str] | None = None,
        drop_once: set[str] | None = None,
        drop_always: set[str] | None = None,
        fail_first_calls: int = 0,
        error: Exception | None = None,
        deltas: dict[str, str] | None = None,
    ) -> None:
        self.verdicts = verdicts or {}
        self.drop_once = set(drop_once or ())
        self.drop_always = set(drop_always or ())
        self.fail_first_calls = fail_first_calls
        self.error = error
        self.deltas = deltas or {}
        self.batches: list[list[str]] = []
        self.schemas: list[dict[str, Any]] = []

    async def complete_json(
        self,
        *,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        model: str | None = None,
        timeout_s: float = 300.0,
    ) -> LLMResult:
        ids = sent_ids(prompt)
        self.batches.append(ids)
        self.schemas.append(schema)
        if self.error is not None:
            raise self.error
        if len(self.batches) <= self.fail_first_calls:
            raise LLMOutputError("truncated")
        answered = [i for i in ids if i not in self.drop_once and i not in self.drop_always]
        self.drop_once -= set(ids)
        entries = {
            i: {
                "verdict": self.verdicts.get(i, "no"),
                "claim": {**CLAIM, "claimed_delta": self.deltas.get(i)},
            }
            for i in answered
        }
        if "results" in schema.get("properties", {}):
            data: Any = {"results": [{"id": i, **v} for i, v in entries.items()]}
        else:
            data = entries
        return LLMResult(data, self.name, model or "m", 2.0, 10 * len(ids), 5 * len(ids), "")


def cfg(**kw: Any) -> ModelConfig:
    base: dict[str, Any] = {"label": "t", "model": "m", "batch_size": 4, "schema_mode": "array"}
    base.update(kw)
    return ModelConfig(**base)


ITEMS = [item(f"I{n}") for n in range(1, 11)]


# ── schema and normalisation ───────────────────────────────────────────────────


def test_keyed_schema_requires_every_id_and_nothing_else():
    schema = keyed_schema(["a", "b"])
    good = {"a": {"verdict": "yes", "claim": CLAIM}, "b": {"verdict": "no", "claim": CLAIM}}
    jsonschema.validate(good, schema)
    validator = jsonschema.Draft202012Validator(schema)
    assert list(validator.iter_errors({"a": good["a"]}))  # b missing
    assert list(validator.iter_errors({**good, "c": good["a"]}))  # extra id


def test_normalise_reads_both_shapes_into_the_same_mapping():
    array = {"results": [{"id": "a", "verdict": "yes", "claim": CLAIM}]}
    keyed = {"a": {"verdict": "yes", "claim": CLAIM}}
    assert (
        normalise(array, "array")
        == normalise(keyed, "keyed")
        == {"a": {"verdict": "yes", "claim": CLAIM}}
    )


# ── completeness protocol ──────────────────────────────────────────────────────


async def test_all_items_get_an_outcome_in_batches_of_the_configured_size():
    backend = FakeBackend({"I3": "yes"})
    run = await screen_items(backend, ITEMS, cfg(batch_size=4))
    assert sorted(run.outcomes) == sorted(i["id"] for i in ITEMS)
    assert [len(b) for b in backend.batches] == [4, 4, 2]
    assert run.outcomes["I3"].verdict == "yes" and run.outcomes["I1"].verdict == "no"
    assert all(o.first_try for o in run.outcomes.values())
    assert run.calls == 3 and run.seconds == 6.0 and run.input_tokens == 100


async def test_dropped_id_is_asked_again_in_a_smaller_batch_and_marked_not_first_try():
    backend = FakeBackend({"I2": "maybe"}, drop_once={"I2"})
    run = await screen_items(backend, ITEMS[:4], cfg(batch_size=4), seed=None)
    assert run.outcomes["I2"].verdict == "maybe" and run.outcomes["I2"].first_try is False
    assert run.outcomes["I1"].first_try is True
    assert backend.batches[0] == ["I1", "I2", "I3", "I4"] and backend.batches[1] == ["I2"]


async def test_id_never_returned_ends_unresolved_never_as_no():
    backend = FakeBackend(drop_always={"I2"})
    run = await screen_items(backend, ITEMS[:4], cfg(batch_size=4), seed=None)
    assert run.outcomes["I2"].verdict is None
    assert run.unresolved == ["I2"]


async def test_unparseable_batch_is_split_and_retried():
    backend = FakeBackend({"I1": "yes"}, fail_first_calls=1)
    run = await screen_items(backend, ITEMS[:4], cfg(batch_size=4), seed=None)
    assert run.failed_calls == 1
    assert [len(b) for b in backend.batches] == [4, 2, 2]
    assert run.outcomes["I1"].verdict == "yes" and not run.unresolved


async def test_id_the_model_invents_is_ignored():
    class Inventing(FakeBackend):
        async def complete_json(self, **kw: Any) -> LLMResult:
            result = await super().complete_json(**kw)
            result.data["results"].append({"id": "GHOST", "verdict": "yes", "claim": CLAIM})
            return result

    run = await screen_items(Inventing(), ITEMS[:2], cfg(batch_size=2))
    assert "GHOST" not in run.outcomes and len(run.outcomes) == 2


async def test_keyed_mode_sends_a_schema_with_exactly_the_batch_ids():
    backend = FakeBackend()
    await screen_items(backend, ITEMS[:3], cfg(batch_size=3, schema_mode="keyed"), seed=None)
    assert backend.schemas[0]["required"] == ["I1", "I2", "I3"]


async def test_limit_error_stops_the_run_and_is_raised():
    with pytest.raises(LLMLimitError):
        await screen_items(FakeBackend(error=LLMLimitError("limit")), ITEMS, cfg())


async def test_seed_shuffles_which_items_share_a_batch():
    a, b = FakeBackend(), FakeBackend()
    await screen_items(a, ITEMS, cfg(batch_size=5), seed=1)
    await screen_items(b, ITEMS, cfg(batch_size=5), seed=2)
    assert a.batches != b.batches and sorted(sum(a.batches, [])) == sorted(sum(b.batches, []))


# ── scoring ────────────────────────────────────────────────────────────────────


def outcomes(**verdicts: str | None) -> dict[str, ItemOutcome]:
    return {k: ItemOutcome(v, None, 1, True) for k, v in verdicts.items()}


def test_recall_counts_yes_and_maybe_and_reports_unresolved_separately():
    items = [item("p1", "pos"), item("p2", "pos"), item("p3", "pos"), item("p4", "pos")]
    s = score(items, outcomes(p1="yes", p2="maybe", p3="no", p4=None))
    assert s["pos"] == 4 and s["pos_retained"] == 2 and s["recall"] == 0.5
    assert s["pos_unresolved"] == 1 and s["strict_recall"] == 0.25


def test_negative_pass_rate_and_unlabelled_pass_rate():
    items = [item("n1", "neg"), item("n2", "neg"), item("u1"), item("u2"), item("u3"), item("u4")]
    s = score(items, outcomes(n1="yes", n2="no", u1="maybe", u2="no", u3="no", u4="no"))
    assert s["neg_pass_rate"] == 0.5 and s["unlabelled_pass_rate"] == 0.25


def test_recall_is_broken_down_by_a_named_field():
    items = [
        item("a", "pos", style="understated"),
        item("b", "pos", style="understated"),
        item("c", "pos", style="hyped"),
    ]
    s = score(items, outcomes(a="no", b="yes", c="yes"), by=("style",))
    assert s["by"]["style"]["understated"] == {"pos": 2, "retained": 1, "recall": 0.5}
    assert s["by"]["style"]["hyped"]["recall"] == 1.0


def test_first_try_completeness_is_the_share_answered_in_the_first_call():
    out = {
        "a": ItemOutcome("no", None, 1, True),
        "b": ItemOutcome("no", None, 2, False),
        "c": ItemOutcome(None, None, 3, False),
        "d": ItemOutcome("yes", None, 1, True),
    }
    s = score([item(k) for k in out], out)
    assert s["first_try_completeness"] == 0.5 and s["unresolved"] == 1


def test_verbatim_and_invented_number_checks_compare_against_the_items_own_text():
    items = [
        item("a", text="We measure 3.1x lower average power than the duty-cycled baseline."),
        item("b", text="Latency drops from 40 ms to 12 ms on a Cortex-M4."),
        item("c", text="No numbers are stated here."),
    ]
    out = {
        "a": ItemOutcome("yes", "3.1x  lower average POWER than the duty-cycled baseline", 1, True),
        "b": ItemOutcome("yes", "latency drops to 9 ms", 1, True),  # 9 is not in the text
        "c": ItemOutcome("no", None, 1, True),
    }
    s = score(items, out)
    assert s["deltas"] == 2 and s["deltas_verbatim"] == 1 and s["deltas_with_invented_number"] == 1


def test_wilson_interval_is_wide_for_small_samples():
    lo, hi = wilson(45, 50)
    assert 0.78 < lo < 0.80 and 0.95 < hi < 0.97
    assert wilson(0, 0) == (0.0, 1.0)


# ── cascade ────────────────────────────────────────────────────────────────────


def test_cascade_keeps_first_pass_yes_and_lets_the_reviewer_rescue_the_rest():
    first = outcomes(a="yes", b="maybe", c="no", d="no", e="no")
    reviewer = outcomes(a="no", b="no", c="yes", d="maybe", e="no")
    result = cascade(first, reviewer, review=("maybe", "no"))
    assert result.retained == {"a": True, "b": False, "c": True, "d": True, "e": False}
    assert result.reviewed == 4 and result.reviewed_fraction == 0.8


def test_cascade_reviewing_only_maybe_keeps_first_pass_no_as_rejected():
    first = outcomes(a="yes", b="maybe", c="no")
    reviewer = outcomes(a="no", b="yes", c="yes")
    result = cascade(first, reviewer, review=("maybe",))
    assert result.retained == {"a": True, "b": True, "c": False} and result.reviewed == 1


def test_cascade_sends_first_pass_unresolved_items_to_the_reviewer():
    first = outcomes(a=None, b="yes")
    reviewer = outcomes(a="yes", b="no")
    result = cascade(first, reviewer, review=("maybe", "no"))
    assert result.retained["a"] is True and result.reviewed == 1


def test_cascade_cost_adds_first_pass_on_all_and_reviewer_on_the_reviewed_share():
    first = outcomes(a="yes", b="no", c="no", d="no")
    reviewer = outcomes(a="no", b="no", c="no", d="no")
    result = cascade(first, reviewer, review=("maybe", "no"))
    assert result.cost(first_s_per_item=1.0, reviewer_s_per_item=4.0) == pytest.approx(
        4 * 1.0 + 3 * 4.0
    )


# ── run file ───────────────────────────────────────────────────────────────────


def test_run_file_records_the_seed_that_ordered_the_batches():
    from tnl.bench_screen import RunResult, run_to_json

    run = RunResult(cfg())
    run.outcomes = outcomes(a="yes")
    assert run_to_json(run, [item("a", "pos")], wall_s=1.0, seed=7)["seed"] == 7
