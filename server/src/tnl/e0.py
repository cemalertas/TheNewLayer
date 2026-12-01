"""E0: measure every AI backend on the same small screening batch.

Also the home of the first version of the screen-all contract
(:data:`SCREEN_SYSTEM`, :data:`SCREEN_SCHEMA`), which later stages import.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import random
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from tnl import cli
from tnl.config import load_settings
from tnl.llm.agy_cli import AgyCLIBackend
from tnl.llm.base import (
    LLMBackend,
    LLMError,
    LLMLimitError,
    LLMOutputError,
    LLMTimeoutError,
    LLMUnavailableError,
)
from tnl.llm.claude_cli import ClaudeCLIBackend
from tnl.llm.codex_cli import CodexCLIBackend
from tnl.llm.ollama import OllamaBackend

_NULLABLE_TEXT = {"type": ["string", "null"]}

SCREEN_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "results": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "id": {"type": "string"},
                    "verdict": {"type": "string", "enum": ["yes", "maybe", "no"]},
                    "claim": {
                        "type": "object",
                        "properties": {
                            "task": _NULLABLE_TEXT,
                            "metric": _NULLABLE_TEXT,
                            "claimed_delta": _NULLABLE_TEXT,
                            "hardware_class": _NULLABLE_TEXT,
                            "evidence_type": {
                                "type": "string",
                                "enum": ["measured", "simulated", "theoretical", "unknown"],
                            },
                        },
                        "required": [
                            "task",
                            "metric",
                            "claimed_delta",
                            "hardware_class",
                            "evidence_type",
                        ],
                        "additionalProperties": False,
                    },
                },
                "required": ["id", "verdict", "claim"],
                "additionalProperties": False,
            },
        }
    },
    "required": ["results"],
    "additionalProperties": False,
}

SCREEN_SYSTEM = """\
You screen new technical items (papers, repositories, parts, filings) for an engineer \
who builds products.

An item is relevant when it REMOVES A PRACTICAL CONSTRAINT: a large drop in energy, \
memory, compute, cost, size or latency; something newly possible on cheap or small \
hardware; a component, material, process or algorithm that is newly available or newly \
usable in a product. Incremental benchmark gains, surveys and pure theory with no path \
to use are not relevant.

For each item return:
- verdict: "yes" if it clearly removes such a constraint, "no" if it clearly does not, \
"maybe" when you are unsure. When in doubt answer "maybe"; a missed item costs more \
than an extra one.
- claim.task: what the work does, in a few words, or null.
- claim.metric: the quantity that improved (for example power, memory, latency, cost), or null.
- claim.claimed_delta: the item's OWN stated comparison, copied word for word \
(for example "3.2x lower power than [12]"). null if the text states none. Never invent \
or compute a number.
- claim.hardware_class: the hardware it runs on or targets, as the text states it, or null.
- claim.evidence_type: "measured" (real hardware or real data), "simulated", \
"theoretical", or "unknown".

Return exactly one result per input id, using the id unchanged. Judge only from the \
text given. Reply with JSON only."""


def build_screen_prompt(items: list[dict[str, Any]]) -> str:
    """The user message for one batch: the items as a JSON list."""
    payload = [{"id": i["id"], "title": i["title"], "abstract": i["abstract"]} for i in items]
    return "Items to screen:\n" + json.dumps(payload, ensure_ascii=False, indent=1)


@dataclass(frozen=True)
class E0Row:
    backend: str
    model: str
    batch_size: int
    ok: bool
    error_kind: str | None  # limit | unavailable | output | timeout
    error_text: str
    calls: int
    latency_s: float | None
    input_tokens: int | None
    output_tokens: int | None
    items_returned: int
    ids_match: bool
    verdicts: dict[str, str] = field(default_factory=dict)


def _error_kind(exc: LLMError) -> str:
    if isinstance(exc, LLMLimitError):
        return "limit"
    if isinstance(exc, LLMUnavailableError):
        return "unavailable"
    if isinstance(exc, LLMOutputError):
        return "output"
    if isinstance(exc, LLMTimeoutError):
        return "timeout"
    return "error"


def _add(total: int | None, value: int | None) -> int | None:
    return None if value is None else (total or 0) + value


async def run_e0(
    backends: list[LLMBackend],
    items: list[dict[str, Any]],
    batch_sizes: list[int],
    seed: int = 0,
    timeout_s: float = 300.0,
) -> list[E0Row]:
    """Screen ``items`` on every backend at every batch size; one row per pair.

    A backend that fails is reported in its row and the run goes on. After a limit or
    unavailable error the backend is not called again.
    """
    rows: list[E0Row] = []
    for backend in backends:
        blocked: tuple[str, str] | None = None
        for size in batch_sizes:
            if blocked is not None:
                rows.append(
                    E0Row(backend.name, "", size, False, blocked[0], blocked[1], 0, None, None,
                          None, 0, False)
                )  # fmt: skip
                continue

            order = list(items)
            random.Random(seed).shuffle(order)
            calls = 0
            latency = 0.0
            tokens_in: int | None = None
            tokens_out: int | None = None
            model = ""
            verdicts: dict[str, str] = {}
            failure: LLMError | None = None

            for start in range(0, len(order), size):
                chunk = order[start : start + size]
                calls += 1
                try:
                    result = await backend.complete_json(
                        system=SCREEN_SYSTEM,
                        prompt=build_screen_prompt(chunk),
                        schema=SCREEN_SCHEMA,
                        timeout_s=timeout_s,
                    )
                except LLMError as exc:
                    failure = exc
                    break
                model = result.model
                latency += result.latency_s
                tokens_in = _add(tokens_in, result.input_tokens)
                tokens_out = _add(tokens_out, result.output_tokens)
                for entry in result.data["results"]:
                    verdicts[str(entry["id"])] = str(entry["verdict"])

            if failure is not None:
                kind = _error_kind(failure)
                if kind in ("limit", "unavailable"):
                    blocked = (kind, str(failure))
                rows.append(
                    E0Row(backend.name, model, size, False, kind, str(failure), calls,
                          latency or None, tokens_in, tokens_out, len(verdicts), False, verdicts)
                )  # fmt: skip
                continue

            expected = {str(i["id"]) for i in items}
            rows.append(
                E0Row(backend.name, model, size, True, None, "", calls, round(latency, 2),
                      tokens_in, tokens_out, len(verdicts), set(verdicts) == expected, verdicts)
            )  # fmt: skip
    return rows


# ── command line ───────────────────────────────────────────────────────────────

METERED = ("claude", "codex", "agy")


def plan_metered(names: list[str], items: int, batch: int, max_calls: int = 1) -> list[str]:
    """The subscription CLIs to call, each once. Raises ``ValueError`` when the batch
    size would need more than ``max_calls`` calls per CLI: those calls are metered."""
    metered = [name for name in dict.fromkeys(names) if name in METERED]
    if not metered:
        return []
    if batch < 1:
        raise ValueError(f"batch size must be at least 1, got {batch}")
    calls = math.ceil(items / batch)
    if calls > max_calls:
        raise ValueError(
            f"batch {batch} needs {calls} calls per subscription CLI for {items} items; "
            f"the limit is {max_calls}. Use --batch {items}, or leave out {', '.join(metered)}."
        )
    return metered


_DEFAULT_ITEMS = Path(__file__).resolve().parents[2] / "tests" / "data" / "e0_items.json"
_VAR_DIR = Path(__file__).resolve().parents[2] / "var" / "e0"


def format_table(rows: list[E0Row]) -> str:
    header = (
        f"{'backend':8} {'model':28} {'batch':>5} {'ok':>3} {'calls':>5} {'secs':>7} "
        f"{'tok_in':>7} {'tok_out':>7} {'ret':>3} {'ids':>3}  error"
    )
    lines = [header]
    for r in rows:
        secs = "-" if r.latency_s is None else f"{r.latency_s:.1f}"
        tin = "-" if r.input_tokens is None else str(r.input_tokens)
        tout = "-" if r.output_tokens is None else str(r.output_tokens)
        error = f"{r.error_kind}: {r.error_text[:70]}" if r.error_kind else ""
        lines.append(
            f"{r.backend:8} {r.model[:28]:28} {r.batch_size:>5} {'y' if r.ok else 'n':>3} "
            f"{r.calls:>5} {secs:>7} {tin:>7} {tout:>7} {r.items_returned:>3} "
            f"{'y' if r.ids_match else 'n':>3}  {error}"
        )
    return "\n".join(lines)


def _configure(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--backends", default="ollama", help="comma list: ollama,claude,codex,agy")
    parser.add_argument("--ollama-models", default="", help="comma list of installed models")
    parser.add_argument("--batch", type=int, default=10)
    parser.add_argument("--seed", type=int, default=0)
    parser.add_argument("--items", type=Path, default=_DEFAULT_ITEMS)
    parser.add_argument("--timeout", type=float, default=300.0)


def _handle(namespace: argparse.Namespace) -> int:
    items = json.loads(namespace.items.read_text(encoding="utf-8"))
    wanted = [b.strip() for b in namespace.backends.split(",") if b.strip()]
    models = [m.strip() for m in namespace.ollama_models.split(",") if m.strip()]
    try:
        metered_names = plan_metered(wanted, len(items), namespace.batch)
    except ValueError as exc:
        print(f"tnl e0: {exc}", file=sys.stderr)
        return 2
    if "claude" in metered_names and not load_settings().claude_billing_confirmed:
        # No Claude CLI call until the owner sets it (final review, finding 13).
        print(
            "tnl e0: claude is not called while claude_billing_confirmed is false; "
            "leave out claude, or have the owner confirm the billing in the settings",
            file=sys.stderr,
        )
        return 2
    makers: dict[str, Callable[[], LLMBackend]] = {
        "claude": ClaudeCLIBackend,
        "codex": CodexCLIBackend,
        "agy": AgyCLIBackend,
    }

    async def run() -> list[E0Row]:
        rows: list[E0Row] = []
        if "ollama" in wanted:
            local: list[LLMBackend] = [OllamaBackend(default_model=m) for m in models]
            # Local calls are free: measure single-item and batched screening.
            rows += await run_e0(
                local, items, [1, namespace.batch], namespace.seed, namespace.timeout
            )
        metered = [makers[name]() for name in metered_names]
        # Subscription CLIs are metered: one batched call each.
        rows += await run_e0(metered, items, [namespace.batch], namespace.seed, namespace.timeout)
        return rows

    rows = asyncio.run(run())
    _VAR_DIR.mkdir(parents=True, exist_ok=True)
    out = _VAR_DIR / f"{datetime.now(UTC).strftime('%Y%m%dT%H%M%SZ')}.json"
    out.write_text(json.dumps([asdict(r) for r in rows], indent=1), encoding="utf-8")
    print(format_table(rows))
    print(f"\nwrote {out}")
    return 0


cli.register("e0", "measure the AI backends on one screening batch", _handle, _configure)
