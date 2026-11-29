"""Claude Code CLI in print mode, using the CLI's own subscription sign-in.

Never uses ``--bare`` (it cannot use the subscription login) and never passes an API key.
"""

from __future__ import annotations

import json
import time
from typing import Any

from tnl.llm.base import (
    LLMOutputError,
    LLMResult,
    extract_json,
    raise_for_failure,
    validate,
)
from tnl.llm.proc import Runner, run_cli

DEFAULT_MODEL = "sonnet"


def _envelope(stdout: str) -> dict[str, Any] | None:
    try:
        parsed = extract_json(stdout)
    except LLMOutputError:
        return None
    return parsed if isinstance(parsed, dict) else None


def _total_input_tokens(usage: dict[str, Any]) -> int | None:
    parts = [
        usage.get("input_tokens"),
        usage.get("cache_creation_input_tokens"),
        usage.get("cache_read_input_tokens"),
    ]
    numbers = [p for p in parts if isinstance(p, int)]
    return sum(numbers) if numbers else None


class ClaudeCLIBackend:
    name = "claude"

    def __init__(self, runner: Runner = run_cli) -> None:
        self._runner = runner

    async def complete_json(
        self,
        *,
        system: str,
        prompt: str,
        schema: dict[str, Any],
        model: str | None = None,
        timeout_s: float = 300.0,
    ) -> LLMResult:
        requested = model or DEFAULT_MODEL
        argv = [
            "claude",
            "-p",
            "--output-format",
            "json",
            "--json-schema",
            json.dumps(schema),
            "--tools",
            "",
            "--no-session-persistence",
            "--strict-mcp-config",
            "--disable-slash-commands",
            "--system-prompt",
            system,
            "--model",
            requested,
        ]
        started = time.perf_counter()
        proc = await self._runner(argv, prompt, timeout_s)
        latency = time.perf_counter() - started

        envelope = _envelope(proc.stdout)
        failed = proc.returncode != 0 or bool(envelope and envelope.get("is_error"))
        if failed:
            said = str(envelope.get("result", "")) if envelope else proc.stdout
            raise_for_failure(self.name, f"{said}\n{proc.stderr}")
        if envelope is None:
            raise LLMOutputError(f"claude: unreadable output: {proc.stdout[:200]!r}")

        data = envelope.get("structured_output")
        if data is None:
            data = extract_json(str(envelope.get("result", "")))
        validate(data, schema)

        raw_usage = envelope.get("usage")
        usage: dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
        models = envelope.get("modelUsage")
        used = next(iter(models), requested) if isinstance(models, dict) and models else requested
        output_tokens = usage.get("output_tokens")
        return LLMResult(
            data=data,
            backend=self.name,
            model=str(used),
            latency_s=latency,
            input_tokens=_total_input_tokens(usage),
            output_tokens=output_tokens if isinstance(output_tokens, int) else None,
            raw=proc.stdout,
        )
