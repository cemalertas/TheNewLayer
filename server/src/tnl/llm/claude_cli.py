"""Claude Code CLI in print mode, using the CLI's own subscription sign-in.

Never uses ``--bare`` (it cannot use the subscription login) and never passes an API key.
"""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
from typing import Any

from tnl.llm.base import (
    LLMOutputError,
    LLMResult,
    extract_json,
    raise_for_failure,
    raise_for_no_result,
    validate,
)
from tnl.llm.proc import Runner, run_cli

DEFAULT_MODEL = "sonnet"
# Always stated: otherwise the call takes the effort of whatever session started it.
DEFAULT_EFFORT = "low"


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


def _models_used(envelope: dict[str, Any], requested: str) -> str:
    """Every model the call ran on, most output first. The CLI may not honour ``--model``."""
    usage = envelope.get("modelUsage")
    if not isinstance(usage, dict) or not usage:
        return requested

    def output_tokens(name: str) -> int:
        entry = usage[name]
        tokens = entry.get("outputTokens") if isinstance(entry, dict) else None
        return tokens if isinstance(tokens, int) else 0

    return "+".join(sorted(usage, key=output_tokens, reverse=True))


class ClaudeCLIBackend:
    name = "claude"

    def __init__(self, runner: Runner = run_cli, effort: str = DEFAULT_EFFORT) -> None:
        self._runner = runner
        self._effort = effort  # low | medium | high | xhigh | max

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
        # An empty folder of its own: the CLI then finds no project instructions or
        # memory to add to the request, and the system prompt stays off the command line.
        with tempfile.TemporaryDirectory(prefix="tnl-claude-") as tmp:
            workdir = Path(tmp)
            system_file = workdir / "system.txt"
            system_file.write_text(system, encoding="utf-8")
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
                # No user plugins, hooks, skills or CLAUDE.md: with them loaded the call
                # ran other models than the one requested and cost twelve times more.
                "--safe-mode",
                "--system-prompt-file",
                str(system_file),
                "--model",
                requested,
                "--effort",
                self._effort,
            ]
            started = time.perf_counter()
            proc = await self._runner(argv, prompt, timeout_s, workdir)
            latency = time.perf_counter() - started

        envelope = _envelope(proc.stdout)
        failed = proc.returncode != 0 or bool(envelope and envelope.get("is_error"))
        if failed:
            said = str(envelope.get("result", "")) if envelope else proc.stdout
            raise_for_failure(self.name, f"{said}\n{proc.stderr}")
        if envelope is None:
            raise_for_no_result(self.name, "unreadable output", f"{proc.stdout}\n{proc.stderr}")

        data = envelope.get("structured_output")
        if data is None:
            data = extract_json(str(envelope.get("result", "")))
        validate(data, schema)

        raw_usage = envelope.get("usage")
        usage: dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
        used = _models_used(envelope, requested)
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
