"""Tests added by the whole-branch review: limits, stdin-only prompts, privacy, partial JSON."""

from __future__ import annotations

import json
import sys
from datetime import datetime
from pathlib import Path

import httpx
import pytest

from tnl.llm.agy_cli import AgyCLIBackend
from tnl.llm.base import (
    LLMLimitError,
    LLMOutputError,
    extract_json,
    looks_like_limit,
    parse_reset_time,
)
from tnl.llm.claude_cli import ClaudeCLIBackend
from tnl.llm.codex_cli import CodexCLIBackend
from tnl.llm.ollama import OllamaBackend
from tnl.llm.proc import ProcResult, child_env, run_cli

from .conftest import SCHEMA, FakeRunner, fixture_text

NOW = datetime(2026, 11, 30, 12, 0)


# ── limit wording and reset times ──────────────────────────────────────────────


@pytest.mark.parametrize(
    "text",
    [
        "You've hit your session limit.",
        "Weekly limit reached. Upgrade to continue.",
        "RESOURCE_EXHAUSTED: quota for this model",
        "HTTP 429 from the provider",
        "You have exceeded your limit for today",
    ],
)
def test_limit_wordings_beyond_the_captured_ones_are_recognised(text: str):
    assert looks_like_limit(text)


def test_ordinary_failure_text_is_not_a_limit():
    assert not looks_like_limit("error: not logged in")
    assert not looks_like_limit("the time limit of the study was 4 weeks")


def test_reset_time_that_is_not_a_real_time_is_none_not_a_crash():
    assert parse_reset_time("Quota exceeded; try again at 3:99 AM", NOW) is None
    assert parse_reset_time("try again at Feb 30th, 2026 3:38 AM.", NOW) is None


# ── partial JSON ───────────────────────────────────────────────────────────────


def test_truncated_object_does_not_yield_its_inner_array():
    with pytest.raises(LLMOutputError):
        extract_json('{"results":[{"id":"a"}],"meta":')


def test_banner_before_an_array_still_parses():
    assert extract_json("note: cached\n[1, 2]") == [1, 2]


# ── child process environment ──────────────────────────────────────────────────


def test_child_environment_drops_api_billing_keys_and_keeps_the_rest():
    env = child_env(
        {
            "PATH": "p",
            "ANTHROPIC_API_KEY": "k",
            "OPENAI_API_KEY": "k",
            "GEMINI_API_KEY": "k",
            "CLAUDE_CODE_OAUTH_TOKEN": "subscription",
        }
    )
    assert env == {"PATH": "p", "CLAUDE_CODE_OAUTH_TOKEN": "subscription"}


async def test_run_cli_child_does_not_see_an_api_key(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "should-not-arrive")
    code = "import os; print(os.environ.get('ANTHROPIC_API_KEY', 'absent'))"
    r = await run_cli([sys.executable, "-c", code], "", 30)
    assert r.stdout.strip() == "absent"


# ── Claude ─────────────────────────────────────────────────────────────────────


async def test_claude_system_prompt_travels_in_a_file_not_on_the_command_line():
    system = "SYSTEM ünïcödé " * 3000  # far past the Windows command-line limit
    seen: dict[str, object] = {}

    def on_call(argv: list[str]) -> None:
        path = Path(argv[argv.index("--system-prompt-file") + 1])
        seen["text"] = path.read_text(encoding="utf-8")
        seen["path"] = path

    fake = FakeRunner(ProcResult(0, fixture_text("claude_ok.json"), ""), on_call)
    await ClaudeCLIBackend(runner=fake).complete_json(system=system, prompt="p", schema=SCHEMA)
    assert seen["text"] == system
    assert "--system-prompt" not in fake.argv and not any("SYSTEM" in a for a in fake.argv)
    assert not Path(str(seen["path"])).exists()  # noqa: ASYNC240 - cleaned up afterwards


async def test_claude_runs_outside_the_project_folder():
    fake = FakeRunner(ProcResult(0, fixture_text("claude_ok.json"), ""))
    await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert fake.cwd is not None
    assert Path.cwd() not in (fake.cwd, *fake.cwd.parents)  # noqa: ASYNC240


async def test_claude_reports_every_model_that_ran():
    fake = FakeRunner(ProcResult(0, fixture_text("claude_ok.json"), ""))
    r = await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert r.model == "claude-opus-5-5+claude-fable-5-2"  # most output tokens first


async def test_claude_exit_zero_with_unreadable_limit_text_is_a_limit():
    fake = FakeRunner(ProcResult(0, "You've hit your session limit. Resets 5pm.", ""))
    with pytest.raises(LLMLimitError) as e:
        await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert e.value.reset_at is None


# ── Antigravity ────────────────────────────────────────────────────────────────


async def test_agy_runs_outside_the_project_folder():
    fake = FakeRunner(ProcResult(0, fixture_text("agy_ok.jsonl"), ""))
    await AgyCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert fake.cwd is not None
    assert Path.cwd() not in (fake.cwd, *fake.cwd.parents)  # noqa: ASYNC240


async def test_agy_plain_quota_message_on_stdout_is_a_limit():
    fake = FakeRunner(ProcResult(1, "Error: quota exceeded for this account\n", ""))
    with pytest.raises(LLMLimitError):
        await AgyCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)


async def test_agy_exit_zero_without_a_result_but_with_limit_text_is_a_limit():
    fake = FakeRunner(ProcResult(0, "rate limit reached, retry later\n", ""))
    with pytest.raises(LLMLimitError):
        await AgyCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)


# ── Codex ──────────────────────────────────────────────────────────────────────


async def test_codex_exit_zero_without_a_message_but_with_a_limit_event_is_a_limit():
    events = json.dumps({"type": "error", "message": "You've hit your usage limit."}) + "\n"
    fake = FakeRunner(ProcResult(0, events, ""))
    with pytest.raises(LLMLimitError):
        await CodexCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)


async def test_codex_plain_quota_message_on_stdout_is_a_limit():
    fake = FakeRunner(ProcResult(1, "quota exceeded\n", ""))
    with pytest.raises(LLMLimitError):
        await CodexCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)


async def test_codex_event_behind_an_ansi_prefix_is_still_read():
    line = json.dumps({"type": "error", "message": "You've hit your usage limit."})
    fake = FakeRunner(ProcResult(1, f"\x1b[31m{line}\x1b[0m\n", ""))
    with pytest.raises(LLMLimitError):
        await CodexCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)


# ── Ollama ─────────────────────────────────────────────────────────────────────


def ollama(handler) -> OllamaBackend:
    return OllamaBackend(default_model="m", transport=httpx.MockTransport(handler))


@pytest.mark.parametrize(
    "response",
    [
        httpx.Response(200, text="<html>proxy error</html>"),
        httpx.Response(200, json=["not", "an", "object"]),
        httpx.Response(200, json={"message": None}),
    ],
)
async def test_ollama_malformed_success_body_is_an_output_error(response: httpx.Response):
    with pytest.raises(LLMOutputError):
        await ollama(lambda request: response).complete_json(system="s", prompt="p", schema=SCHEMA)


async def test_ollama_sends_the_project_user_agent():
    seen: dict[str, str] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["ua"] = request.headers["user-agent"]
        return httpx.Response(200, json={"message": {"content": '{"ok": true}'}})

    await ollama(handler).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert seen["ua"] == "tnl/0.1"


async def test_claude_starts_without_the_owners_plugins_hooks_and_settings():
    """A nested call that loads user plugins ran other models than the one asked for."""
    fake = FakeRunner(ProcResult(0, fixture_text("claude_ok.json"), ""))
    await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert "--safe-mode" in fake.argv
    assert fake.argv[fake.argv.index("--model") + 1] == "sonnet"


async def test_claude_asks_for_low_effort_unless_told_otherwise():
    """Screening is cheap work; an inherited session default must not raise its cost."""
    fake = FakeRunner(ProcResult(0, fixture_text("claude_ok.json"), ""))
    await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert fake.argv[fake.argv.index("--effort") + 1] == "low"

    fake = FakeRunner(ProcResult(0, fixture_text("claude_ok.json"), ""))
    backend = ClaudeCLIBackend(runner=fake, effort="high")
    await backend.complete_json(system="s", prompt="p", schema=SCHEMA)
    assert fake.argv[fake.argv.index("--effort") + 1] == "high"
