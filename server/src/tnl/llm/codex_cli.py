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

from tnl.llm.base import LLMOutputError, LLMResult, extract_json, raise_for_failure, validate
from tnl.llm.proc import Runner, run_cli


def _events(stdout: str) -> list[dict[str, Any]]:
    events: list[dict[str, Any]] = []
    for line in stdout.splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(parsed, dict):
            events.append(parsed)
    return events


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

        events = _events(proc.stdout)
        if proc.returncode != 0:
            raise_for_failure(self.name, f"{_error_text(events)}\n{proc.stderr}")
        if not answer.strip():
            raise LLMOutputError("codex: finished without a final message")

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
