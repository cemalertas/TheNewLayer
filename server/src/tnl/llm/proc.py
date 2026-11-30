"""Run a CLI as a child process: prompt in on stdin, text out, hard timeout."""

from __future__ import annotations

import asyncio
import os
import shutil
import subprocess
import sys
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from pathlib import Path

from tnl.llm.base import LLMTimeoutError, LLMUnavailableError


@dataclass(frozen=True)
class ProcResult:
    returncode: int
    stdout: str
    stderr: str


Runner = Callable[..., Awaitable[ProcResult]]

# Variables that make a CLI bill an API account instead of using its subscription sign-in.
API_BILLING_ENV = frozenset(
    {
        "ANTHROPIC_API_KEY",
        "ANTHROPIC_AUTH_TOKEN",
        "CLAUDE_CODE_USE_BEDROCK",
        "CLAUDE_CODE_USE_VERTEX",
        "OPENAI_API_KEY",
        "CODEX_API_KEY",
        "AZURE_OPENAI_API_KEY",
        "GEMINI_API_KEY",
        "GOOGLE_API_KEY",
        "GOOGLE_GENAI_API_KEY",
    }
)


def child_env(environ: dict[str, str]) -> dict[str, str]:
    """The environment a CLI child gets: ours, without anything that selects API billing."""
    return {k: v for k, v in environ.items() if k.upper() not in API_BILLING_ENV}


def resolve_argv(argv: list[str]) -> list[str]:
    """Resolve the executable. npm installs CLIs as ``.cmd`` shims on Windows, which
    cannot be started directly, so those are run through ``cmd /c``."""
    found = shutil.which(argv[0])
    if found is None:
        raise LLMUnavailableError(f"command not found: {argv[0]}")
    if sys.platform == "win32" and found.lower().endswith((".cmd", ".bat")):
        return ["cmd", "/c", found, *argv[1:]]
    return [found, *argv[1:]]


async def _kill_tree(process: asyncio.subprocess.Process) -> None:
    if process.returncode is not None:
        return
    if sys.platform == "win32":
        killer = await asyncio.create_subprocess_exec(
            "taskkill",
            "/T",
            "/F",
            "/PID",
            str(process.pid),
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        await killer.wait()
    else:
        process.kill()
    await process.wait()


async def run_cli(
    argv: list[str], stdin_text: str, timeout_s: float, cwd: Path | None = None
) -> ProcResult:
    """Run ``argv`` with ``stdin_text`` (UTF-8) and return its exit code and output.

    A non-zero exit code is returned, not raised: callers read the error text.
    Raises :class:`LLMUnavailableError` if the command does not exist and
    :class:`LLMTimeoutError` if it runs past ``timeout_s`` (the process tree is killed).
    """
    resolved = resolve_argv(argv)
    try:
        process = await asyncio.create_subprocess_exec(
            *resolved,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=str(cwd) if cwd is not None else None,
            env=child_env(dict(os.environ)),
        )
    except OSError as exc:
        raise LLMUnavailableError(f"could not start {argv[0]}: {exc}") from exc

    try:
        async with asyncio.timeout(timeout_s):
            stdout, stderr = await process.communicate(stdin_text.encode("utf-8"))
    except TimeoutError as exc:
        await _kill_tree(process)
        raise LLMTimeoutError(f"{argv[0]} did not finish within {timeout_s:g}s") from exc

    return ProcResult(
        returncode=process.returncode if process.returncode is not None else -1,
        stdout=stdout.decode("utf-8", errors="replace"),
        stderr=stderr.decode("utf-8", errors="replace"),
    )
