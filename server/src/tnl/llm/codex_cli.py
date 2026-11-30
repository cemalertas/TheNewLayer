"""Codex CLI in non-interactive mode, using the CLI's ChatGPT sign-in.

Runs read-only and ephemeral inside a throwaway directory, so the model can
neither see the project nor leave session files behind.
"""

from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path
from typing import Any

from tnl.llm.base import (
    LLMResult,
    extract_json,
    raise_for_failure,
    raise_for_no_result,
    strip_ansi,
    validate,
)
from tnl.llm.proc import Runner, run_cli


def _split(stdout: str) -> tuple[list[dict[str, Any]], str]:
    """The JSON events in the stream, and whatever else was printed beside them."""
    events: list[dict[str, Any]] = []
    other: list[str] = []
    for line in strip_ansi(stdout).splitlines():
        line = line.strip()
        parsed: Any = None
        if line.startswith("{"):
            try:
                parsed = json.loads(line)
            except json.JSONDecodeError:
                parsed = None
        if isinstance(parsed, dict):
            events.append(parsed)
        elif line:
            other.append(line)
    return events, "\n".join(other)


def _error_text(events: list[dict[str, Any]]) -> str:
    messages: list[str] = []
    for event in events:
        if event.get("type") == "error" and event.get("message"):
            messages.append(str(event["message"]))
        error = event.get("error")
        if isinstance(error, dict) and error.get("message"):
            messages.append(str(error["message"]))
    return "\n".join(dict.fromkeys(messages))


def _usage(events: list[dict[str, Any]]) -> tuple[int | None, int | None]:
    for event in reversed(events):
        usage = event.get("usage")
        if isinstance(usage, dict):
            tokens_in, tokens_out = usage.get("input_tokens"), usage.get("output_tokens")
            return (
                tokens_in if isinstance(tokens_in, int) else None,
                tokens_out if isinstance(tokens_out, int) else None,
            )
    return None, None


class CodexCLIBackend:
    name = "codex"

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
        with tempfile.TemporaryDirectory(prefix="tnl-codex-") as tmp:
            workdir = Path(tmp)
            schema_file = workdir / "schema.json"
            last_message = workdir / "last-message.txt"
            schema_file.write_text(json.dumps(schema), encoding="utf-8")

            argv = [
                "codex",
                "exec",
                "--json",
                "--output-schema",
                str(schema_file),
                "--sandbox",
                "read-only",
                "--ephemeral",
                "--skip-git-repo-check",
                "-C",
                str(workdir),
                "-o",
                str(last_message),
            ]
            if model:
                argv += ["-m", model]
            argv.append("-")  # read the prompt from stdin

            started = time.perf_counter()
            proc = await self._runner(argv, f"{system}\n\n{prompt}", timeout_s, workdir)
            latency = time.perf_counter() - started
            answer = last_message.read_text(encoding="utf-8") if last_message.exists() else ""

        events, other = _split(proc.stdout)
        said = f"{_error_text(events)}\n{other}\n{proc.stderr}"
        if proc.returncode != 0:
            raise_for_failure(self.name, said)
        if not answer.strip():
            raise_for_no_result(self.name, "finished without a final message", said)

        data = extract_json(answer)
        validate(data, schema)
        tokens_in, tokens_out = _usage(events)
        return LLMResult(
            data=data,
            backend=self.name,
            model=model or "default",
            latency_s=latency,
            input_tokens=tokens_in,
            output_tokens=tokens_out,
            raw=answer,
        )
