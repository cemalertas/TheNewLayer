"""Antigravity CLI in headless stream mode, using its cached sign-in.

``agy -p`` takes the prompt as a command-line value. Stream mode is the only
way to deliver it on stdin, so that is what this adapter uses. Tool permissions
are never auto-approved: a tool the model reaches for is soft-denied by the CLI.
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
    validate,
)
from tnl.llm.proc import Runner, run_cli


def _final_result(stdout: str) -> dict[str, Any] | None:
    for line in reversed(stdout.splitlines()):
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if isinstance(event, dict) and event.get("event") == "result":
            result = event.get("result")
            return result if isinstance(result, dict) else None
    return None


class AgyCLIBackend:
    name = "agy"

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
        argv = [
            "agy",
            "--input-format",
            "stream-json",
            "--output-format",
            "stream-json",
            "--json-schema",
            json.dumps(schema),
            "--print-timeout",
            f"{max(1, int(timeout_s))}s",
        ]
        if model:
            argv += ["--model", model]
        message = {"event": "user", "message": {"content": f"{system}\n\n{prompt}"}}

        started = time.perf_counter()
        # The CLI's own timeout fires first; ours is the backstop if it hangs.
        # It runs in an empty folder so no project instructions join the request.
        with tempfile.TemporaryDirectory(prefix="tnl-agy-") as tmp:
            proc = await self._runner(argv, json.dumps(message) + "\n", timeout_s + 15, Path(tmp))
        latency = time.perf_counter() - started

        result = _final_result(proc.stdout)
        status = str(result.get("status", "")) if result else ""
        if proc.returncode != 0 or (result is not None and status != "SUCCESS"):
            said = str(result.get("error", "")) if result else proc.stdout
            raise_for_failure(self.name, f"{said}\n{proc.stderr}")
        if result is None:
            raise_for_no_result(self.name, "no result event", f"{proc.stdout}\n{proc.stderr}")

        data = result.get("structured_output")
        if data is None:
            data = extract_json(str(result.get("response", "")))
        validate(data, schema)

        raw_usage = result.get("usage")
        usage: dict[str, Any] = raw_usage if isinstance(raw_usage, dict) else {}
        tokens_in, tokens_out = usage.get("input_tokens"), usage.get("output_tokens")
        return LLMResult(
            data=data,
            backend=self.name,
            model=model or "default",
            latency_s=latency,
            input_tokens=tokens_in if isinstance(tokens_in, int) else None,
            output_tokens=tokens_out if isinstance(tokens_out, int) else None,
            raw=json.dumps(result),
        )
