"""Benchmark local models on the screen-all task.

Runs every item through a model in batches, enforces that each id gets exactly one
answer (asking again in smaller batches when ids are dropped), and scores recall,
pass rate, completeness, copy-faithfulness and speed. Also composes two runs into
a cascade (small first pass, larger reviewer) without running anything again.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import re
import subprocess
import threading
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from tnl import cli
from tnl.e0 import SCREEN_SCHEMA, SCREEN_SYSTEM, build_screen_prompt
from tnl.llm.base import LLMBackend, LLMOutputError, LLMTimeoutError
from tnl.llm.ollama import OllamaBackend

RETAINED = ("yes", "maybe")

_ITEM_SCHEMA: dict[str, Any] = SCREEN_SCHEMA["properties"]["results"]["items"]
_KEYED_ENTRY_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {k: v for k, v in _ITEM_SCHEMA["properties"].items() if k != "id"},
    "required": ["verdict", "claim"],
    "additionalProperties": False,
}

KEYED_SYSTEM = SCREEN_SYSTEM.replace(
    "Return exactly one result per input id, using the id unchanged.",
    "Return one JSON object whose keys are the input ids, each with its own result. "
    "Every input id must appear exactly once as a key.",
)


def keyed_schema(ids: list[str]) -> dict[str, Any]:
    """A schema with one required property per id, so no id can be dropped or added."""
    return {
        "type": "object",
        "properties": {i: _KEYED_ENTRY_SCHEMA for i in ids},
        "required": list(ids),
        "additionalProperties": False,
    }


def normalise(data: Any, schema_mode: str) -> dict[str, dict[str, Any]]:
    """Bring either answer shape to ``{id: {"verdict", "claim"}}``."""
    if schema_mode == "keyed":
        return {str(k): {"verdict": v["verdict"], "claim": v["claim"]} for k, v in data.items()}
    return {
        str(entry["id"]): {"verdict": entry["verdict"], "claim": entry["claim"]}
        for entry in data["results"]
    }


@dataclass(frozen=True)
class ModelConfig:
    label: str
    model: str
    batch_size: int = 10
    schema_mode: str = "keyed"  # "keyed" | "array"
    think: bool | str | None = None  # passed to the runtime; None = do not send
    num_ctx: int = 16384


@dataclass(frozen=True)
class ItemOutcome:
    verdict: str | None  # None = unresolved: the model never returned this id
    claimed_delta: str | None
    attempts: int
    first_try: bool


@dataclass
class RunResult:
    config: ModelConfig
    outcomes: dict[str, ItemOutcome] = field(default_factory=dict)
    seconds: float = 0.0  # sum of model latency over all calls
    calls: int = 0
    failed_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    vram_peak_mib: int | None = None
    gpu_fraction: float | None = None

    @property
    def unresolved(self) -> list[str]:
        return sorted(i for i, o in self.outcomes.items() if o.verdict is None)


async def screen_items(
    backend: LLMBackend,
    items: list[dict[str, Any]],
    config: ModelConfig,
    seed: int | None = 0,
    timeout_s: float = 600.0,
) -> RunResult:
    """Screen every item. An id the model does not return is asked again in a smaller
    batch, down to a single item; if it still does not come back it is recorded as
    unresolved, never as "no". Limit and unavailable errors are raised to the caller."""
    run = RunResult(config)
    order = list(items)
    if seed is not None:
        random.Random(seed).shuffle(order)
    by_id = {str(i["id"]): i for i in order}

    async def resolve(chunk: list[dict[str, Any]], depth: int) -> None:
        ids = [str(i["id"]) for i in chunk]
        if config.schema_mode == "keyed":
            system, schema = KEYED_SYSTEM, keyed_schema(ids)
        else:
            system, schema = SCREEN_SYSTEM, SCREEN_SCHEMA
        run.calls += 1
        answered: dict[str, dict[str, Any]] = {}
        started = time.perf_counter()
        try:
            result = await backend.complete_json(
                system=system,
                prompt=build_screen_prompt(chunk),
                schema=schema,
                model=config.model,
                timeout_s=timeout_s,
            )
        except (LLMOutputError, LLMTimeoutError):
            run.failed_calls += 1
            run.seconds += time.perf_counter() - started  # a failed call still cost its time
        else:
            run.seconds += result.latency_s
            run.input_tokens += result.input_tokens or 0
            run.output_tokens += result.output_tokens or 0
            answered = normalise(result.data, config.schema_mode)

        for item_id in ids:
            if item_id in answered:
                entry = answered[item_id]
                run.outcomes[item_id] = ItemOutcome(
                    verdict=str(entry["verdict"]),
                    claimed_delta=entry["claim"].get("claimed_delta"),
                    attempts=depth + 1,
                    first_try=depth == 0,
                )

        missing = [by_id[i] for i in ids if i not in answered]
        if not missing:
            return
        if len(chunk) == 1:
            run.outcomes[ids[0]] = ItemOutcome(None, None, depth + 1, False)
            return
        half = max(1, math.ceil(len(missing) / 2)) if len(missing) == len(chunk) else len(missing)
        for start in range(0, len(missing), half):
            await resolve(missing[start : start + half], depth + 1)

    for start in range(0, len(order), config.batch_size):
        await resolve(order[start : start + config.batch_size], 0)
    return run


# ── scoring ────────────────────────────────────────────────────────────────────


def wilson(successes: int, n: int, z: float = 1.96) -> tuple[float, float]:
    """95% Wilson score interval for a proportion."""
    if n == 0:
        return (0.0, 1.0)
    p = successes / n
    denom = 1 + z * z / n
    centre = (p + z * z / (2 * n)) / denom
    margin = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / denom
    return (max(0.0, centre - margin), min(1.0, centre + margin))


def _squash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


_NUMBER = re.compile(r"\d+(?:[.,]\d+)?")


def _ratio(part: int, whole: int) -> float | None:
    return round(part / whole, 4) if whole else None


def score(
    items: list[dict[str, Any]],
    outcomes: dict[str, ItemOutcome],
    by: tuple[str, ...] = (),
) -> dict[str, Any]:
    """Quality numbers for one run. Items carry ``label`` "pos", "neg" or None."""
    pos = [i for i in items if i.get("label") == "pos"]
    neg = [i for i in items if i.get("label") == "neg"]
    unlabelled = [i for i in items if i.get("label") is None]

    def verdict(item: dict[str, Any]) -> str | None:
        outcome = outcomes.get(str(item["id"]))
        return outcome.verdict if outcome else None

    def retained(group: list[dict[str, Any]]) -> int:
        return sum(verdict(i) in RETAINED for i in group)

    breakdown: dict[str, dict[str, dict[str, Any]]] = {}
    for field_name in by:
        groups: dict[str, list[dict[str, Any]]] = {}
        for i in pos:
            groups.setdefault(str(i.get(field_name)), []).append(i)
        breakdown[field_name] = {
            value: {"pos": len(g), "retained": retained(g), "recall": _ratio(retained(g), len(g))}
            for value, g in sorted(groups.items())
        }

    deltas = verbatim = invented = 0
    for item in items:
        outcome = outcomes.get(str(item["id"]))
        if outcome is None or not outcome.claimed_delta:
            continue
        deltas += 1
        text = _squash(f"{item.get('title', '')} {item.get('abstract', '')}")
        delta = _squash(outcome.claimed_delta)
        if delta in text:
            verbatim += 1
        source_numbers = set(_NUMBER.findall(text))
        if any(number not in source_numbers for number in _NUMBER.findall(delta)):
            invented += 1

    # Every item asked for, answered or not: a missing outcome is an unresolved item.
    seen = [outcomes.get(str(i["id"])) for i in items]
    return {
        "items": len(items),
        "pos": len(pos),
        "pos_retained": retained(pos),
        "pos_unresolved": sum(verdict(i) is None for i in pos),
        "recall": _ratio(retained(pos), len(pos)),
        "recall_ci": wilson(retained(pos), len(pos)) if pos else None,
        "strict_recall": _ratio(sum(verdict(i) == "yes" for i in pos), len(pos)),
        "neg": len(neg),
        "neg_pass_rate": _ratio(retained(neg), len(neg)),
        "unlabelled": len(unlabelled),
        "unlabelled_pass_rate": _ratio(retained(unlabelled), len(unlabelled)),
        "unresolved": sum(o is None or o.verdict is None for o in seen),
        "first_try_completeness": _ratio(
            sum(o is not None and o.first_try for o in seen), len(seen)
        ),
        "deltas": deltas,
        "deltas_verbatim": verbatim,
        "deltas_with_invented_number": invented,
        "by": breakdown,
    }


# ── cascade ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class CascadeResult:
    retained: dict[str, bool | None]  # None: the reviewer gave no answer
    reviewed: int
    reviewed_fraction: float

    def cost(self, first_s_per_item: float, reviewer_s_per_item: float) -> float:
        """Model-seconds for the whole set: first pass on everything, reviewer on its share."""
        return len(self.retained) * first_s_per_item + self.reviewed * reviewer_s_per_item

    def as_outcomes(self) -> dict[str, ItemOutcome]:
        verdicts = {True: "yes", False: "no", None: None}
        return {
            i: ItemOutcome(verdicts[kept], None, 1, kept is not None)
            for i, kept in self.retained.items()
        }


def cascade(
    first: dict[str, ItemOutcome],
    reviewer: dict[str, ItemOutcome],
    review: tuple[str, ...] = ("maybe", "no"),
) -> CascadeResult:
    """Combine two finished runs. The first pass keeps its "yes"; verdicts listed in
    ``review`` (and anything unresolved) go to the reviewer, which keeps what it rates
    "yes" or "maybe". A first-pass verdict not sent for review stands as it is. An item
    the reviewer has no answer for stays unresolved; it is never counted as rejected."""
    retained: dict[str, bool | None] = {}
    reviewed = 0
    for item_id, outcome in first.items():
        if outcome.verdict is None or outcome.verdict in review:
            reviewed += 1
            second = reviewer.get(item_id)
            answered = second is not None and second.verdict is not None
            retained[item_id] = second.verdict in RETAINED if second and answered else None
        else:
            retained[item_id] = outcome.verdict in RETAINED
    fraction = reviewed / len(first) if first else 0.0
    return CascadeResult(retained, reviewed, fraction)


# ── GPU measurement ────────────────────────────────────────────────────────────


class VramSampler:
    """Polls ``nvidia-smi`` in a thread and keeps the peak memory in use (MiB)."""

    def __init__(self, interval_s: float = 1.0) -> None:
        self.peak: int | None = None
        self._interval = interval_s
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True)

    def _read(self) -> int | None:
        try:
            out = subprocess.run(
                ["nvidia-smi", "--query-gpu=memory.used", "--format=csv,noheader,nounits"],
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            ).stdout
            return int(out.strip().splitlines()[0])
        except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
            return None

    def _loop(self) -> None:
        while not self._stop.is_set():
            value = self._read()
            if value is not None and (self.peak is None or value > self.peak):
                self.peak = value
            self._stop.wait(self._interval)

    def __enter__(self) -> VramSampler:
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        self._thread.join(timeout=15)


def _ollama_gpu_fraction(base_url: str, model: str) -> float | None:
    """Share of the loaded model that sits in GPU memory, per Ollama's own accounting."""
    try:
        loaded = httpx.get(f"{base_url}/api/ps", timeout=10).json().get("models", [])
    except (httpx.HTTPError, ValueError):
        return None
    for entry in loaded:
        if entry.get("name") == model or entry.get("model") == model:
            size, on_gpu = entry.get("size"), entry.get("size_vram")
            if isinstance(size, int) and isinstance(on_gpu, int) and size:
                return round(on_gpu / size, 3)
    return None


def _ollama_unload(base_url: str, model: str) -> None:
    try:
        httpx.post(f"{base_url}/api/generate", json={"model": model, "keep_alive": 0}, timeout=60)
    except httpx.HTTPError:
        pass


# ── command line ───────────────────────────────────────────────────────────────

_VAR_DIR = Path(__file__).resolve().parents[2] / "var" / "bench"
_DEFAULT_SET = Path(__file__).resolve().parents[2] / "bench" / "screen_v0.json"
OLLAMA_URL = "http://127.0.0.1:11434"


def _parse_think(value: str) -> bool | str | None:
    return {"off": False, "on": True, "default": None}.get(value, value)


def run_to_json(
    run: RunResult, items: list[dict[str, Any]], wall_s: float, seed: int | None = None
) -> dict[str, Any]:
    n = len(run.outcomes) or 1
    return {
        "config": asdict(run.config),
        "seed": seed,
        "calls": run.calls,
        "failed_calls": run.failed_calls,
        "model_seconds": round(run.seconds, 2),
        "wall_seconds": round(wall_s, 2),
        "seconds_per_item": round(run.seconds / n, 3),
        "items_per_minute": round(60 * n / wall_s, 1) if wall_s else None,
        "input_tokens": run.input_tokens,
        "output_tokens": run.output_tokens,
        "vram_peak_mib": run.vram_peak_mib,
        "gpu_fraction": run.gpu_fraction,
        "score": score(items, run.outcomes, by=("subset", "style", "discipline", "kind")),
        "outcomes": {i: asdict(o) for i, o in run.outcomes.items()},
    }


def _configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--models", required=True, help="comma list of Ollama model names")
    parser.add_argument("--set", type=Path, default=_DEFAULT_SET, dest="item_set")
    parser.add_argument("--batch", type=int, default=10)
    parser.add_argument("--schema", choices=["keyed", "array"], default="keyed")
    parser.add_argument("--think", default="off", help="off | on | default | low | medium | high")
    parser.add_argument("--num-ctx", type=int, default=16384)
    parser.add_argument("--limit", type=int, default=0, help="use only the first N items")
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--timeout", type=float, default=600.0)
    parser.add_argument("--tag", default="", help="suffix for the output file name")


def _handle(namespace: argparse.Namespace) -> int:
    items: list[dict[str, Any]] = json.loads(namespace.item_set.read_text(encoding="utf-8"))
    if namespace.limit:
        items = items[: namespace.limit]
    think = _parse_think(namespace.think)
    _VAR_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")

    for model in [m.strip() for m in namespace.models.split(",") if m.strip()]:
        config = ModelConfig(
            label=f"{model}|b{namespace.batch}|{namespace.schema}|think={namespace.think}",
            model=model,
            batch_size=namespace.batch,
            schema_mode=namespace.schema,
            think=think,
            num_ctx=namespace.num_ctx,
        )
        backend = OllamaBackend(
            default_model=model, base_url=OLLAMA_URL, think=think, num_ctx=namespace.num_ctx
        )
        started = time.perf_counter()
        error = ""
        with VramSampler() as sampler:
            try:
                run = asyncio.run(
                    screen_items(backend, items, config, namespace.seed, namespace.timeout)
                )
            except Exception as exc:  # one broken model must not stop the others
                run = RunResult(config)
                error = f"{type(exc).__name__}: {exc}"
        wall = time.perf_counter() - started
        run.vram_peak_mib = sampler.peak
        run.gpu_fraction = _ollama_gpu_fraction(OLLAMA_URL, model)
        payload = run_to_json(run, items, wall, namespace.seed)
        payload["error"] = error
        safe = re.sub(r"[^A-Za-z0-9_.-]+", "_", model)
        out = _VAR_DIR / f"{stamp}_{safe}_b{namespace.batch}_{namespace.schema}{namespace.tag}.json"
        out.write_text(json.dumps(payload, indent=1), encoding="utf-8")
        s = payload["score"]
        print(
            f"{model[:44]:44} recall={s['recall']} neg_pass={s['neg_pass_rate']} "
            f"bg_pass={s['unlabelled_pass_rate']} first_try={s['first_try_completeness']} "
            f"unresolved={s['unresolved']} s/item={payload['seconds_per_item']} "
            f"vram={run.vram_peak_mib} gpu={run.gpu_fraction} {error[:80]}",
            flush=True,
        )
        _ollama_unload(OLLAMA_URL, model)
    return 0


cli.register("bench-screen", "benchmark local models on the screening task", _handle, _configure)
