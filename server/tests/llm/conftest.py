from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from tnl.llm.proc import ProcResult

FIXTURES = Path(__file__).parent / "fixtures"

SCHEMA = {
    "type": "object",
    "properties": {"ok": {"type": "boolean"}},
    "required": ["ok"],
    "additionalProperties": False,
}


def fixture_text(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


class FakeRunner:
    """Stands in for run_cli: records the call and returns a canned result."""

    def __init__(
        self,
        result: ProcResult,
        on_call: Callable[[list[str]], None] | None = None,
    ) -> None:
        self.result = result
        self.on_call = on_call
        self.argv: list[str] = []
        self.stdin = ""
        self.cwd: Path | None = None
        self.calls = 0

    async def __call__(
        self, argv: list[str], stdin_text: str, timeout_s: float, cwd: Path | None = None
    ) -> ProcResult:
        self.calls += 1
        self.argv = argv
        self.stdin = stdin_text
        self.cwd = cwd
        if self.on_call is not None:
            self.on_call(argv)
        return self.result


@pytest.fixture
def schema() -> dict:
    return SCHEMA
