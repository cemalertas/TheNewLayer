"""Claude, Codex and Antigravity adapters, driven by a fake runner and captured output."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from tnl.llm.agy_cli import AgyCLIBackend
from tnl.llm.base import LLMLimitError, LLMOutputError, LLMUnavailableError
from tnl.llm.claude_cli import ClaudeCLIBackend
from tnl.llm.codex_cli import CodexCLIBackend
from tnl.llm.proc import ProcResult

from .conftest import SCHEMA, FakeRunner, fixture_text

LIMIT_TEXT = "You’ve hit your usage limit. Upgrade to Pro or try again at 3:38 AM."


# ── output builders ────────────────────────────────────────────────────────────
# These success envelopes are built from the field names seen in the real captures.
# The real success captures (claude_ok.json, codex_ok.jsonl) have their own tests below.


def claude_envelope(**overrides) -> str:
    envelope = json.loads(fixture_text("claude_auth_expired.json"))
    envelope.update(
        is_error=False,
        result='{"ok": true}',
        terminal_reason="completed",
        usage={"input_tokens": 40, "cache_read_input_tokens": 60, "output_tokens": 9},
        modelUsage={"claude-sonnet-5-5": {}},
    )
    envelope.update(overrides)
    return json.dumps(envelope)


def codex_success_events() -> str:
    events = [
        {"type": "thread.started", "thread_id": "t"},
        {"type": "turn.started"},
        {"type": "turn.completed", "usage": {"input_tokens": 120, "output_tokens": 7}},
    ]
    return "\n".join(json.dumps(e) for e in events) + "\n"


def write_last_message(text: str):
    def on_call(argv: list[str]) -> None:
        Path(argv[argv.index("-o") + 1]).write_text(text, encoding="utf-8")

    return on_call


def agy_result(**overrides) -> str:
    lines = fixture_text("agy_ok.jsonl").splitlines()
    final = json.loads(lines[-1])
    final["result"].update(overrides)
    return "\n".join([*lines[:-1], json.dumps(final)]) + "\n"


# ── Claude ─────────────────────────────────────────────────────────────────────


async def test_claude_success_parses_result_and_usage():
    fake = FakeRunner(ProcResult(0, claude_envelope(), ""))
    r = await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert r.data == {"ok": True} and r.backend == "claude"
    assert r.input_tokens == 100 and r.output_tokens == 9
    assert r.model == "claude-sonnet-5-5" and r.latency_s >= 0


async def test_claude_prefers_structured_output_field():
    out = claude_envelope(result="done", structured_output={"ok": False})
    fake = FakeRunner(ProcResult(0, out, ""))
    r = await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert r.data == {"ok": False}


async def test_claude_prompt_goes_to_stdin_not_argv():
    fake = FakeRunner(ProcResult(0, claude_envelope(), ""))
    await ClaudeCLIBackend(runner=fake).complete_json(
        system="s", prompt="SECRET-PROMPT", schema=SCHEMA
    )
    assert "SECRET-PROMPT" not in " ".join(fake.argv) and fake.stdin == "SECRET-PROMPT"


async def test_claude_argv_never_contains_bare_and_disables_tools():
    fake = FakeRunner(ProcResult(0, claude_envelope(), ""))
    await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert "--bare" not in fake.argv
    assert fake.argv[fake.argv.index("--tools") + 1] == ""
    assert "--no-session-persistence" in fake.argv and "--strict-mcp-config" in fake.argv


async def test_claude_schema_violation_raises_output_error():
    fake = FakeRunner(ProcResult(0, claude_envelope(result='{"ok": "yes"}'), ""))
    with pytest.raises(LLMOutputError):
        await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)


async def test_claude_real_auth_expired_capture_raises_unavailable():
    fake = FakeRunner(ProcResult(1, fixture_text("claude_auth_expired.json"), ""))
    with pytest.raises(LLMUnavailableError) as e:
        await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert "authenticate" in str(e.value)


async def test_claude_limit_text_raises_limit_error():
    out = claude_envelope(is_error=True, result=LIMIT_TEXT)
    fake = FakeRunner(ProcResult(1, out, ""))
    with pytest.raises(LLMLimitError) as e:
        await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert e.value.reset_at is not None and (e.value.reset_at.hour, e.value.reset_at.minute) == (
        3,
        38,
    )


async def test_claude_unknown_limit_wording_has_no_reset_time():
    fake = FakeRunner(ProcResult(1, "", "usage limit exceeded"))
    with pytest.raises(LLMLimitError) as e:
        await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert e.value.reset_at is None


async def test_claude_text_mentioning_rate_limit_in_a_good_answer_is_not_an_error():
    out = claude_envelope(result='{"ok": true}', note="paper studies API rate limit behaviour")
    fake = FakeRunner(ProcResult(0, out, ""))
    r = await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert r.data == {"ok": True}


async def test_claude_banner_before_json_is_tolerated():
    fake = FakeRunner(ProcResult(0, "\x1b[2mupdate available\x1b[0m\n" + claude_envelope(), ""))
    r = await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert r.data == {"ok": True}


# ── Codex ──────────────────────────────────────────────────────────────────────


async def test_codex_success_reads_last_message_file():
    fake = FakeRunner(ProcResult(0, codex_success_events(), ""), write_last_message('{"ok": true}'))
    r = await CodexCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert r.data == {"ok": True} and r.backend == "codex"
    assert r.input_tokens == 120 and r.output_tokens == 7


async def test_codex_runs_read_only_and_ephemeral_in_a_temp_dir(tmp_path):
    seen: dict[str, object] = {}

    def on_call(argv: list[str]) -> None:
        workdir = Path(argv[argv.index("-C") + 1])
        schema_file = Path(argv[argv.index("--output-schema") + 1])
        seen["workdir_exists"] = workdir.is_dir()
        seen["schema"] = json.loads(schema_file.read_text(encoding="utf-8"))
        seen["workdir"] = workdir
        write_last_message('{"ok": true}')(argv)

    fake = FakeRunner(ProcResult(0, codex_success_events(), ""), on_call)
    await CodexCLIBackend(runner=fake).complete_json(system="SYS", prompt="PROMPT", schema=SCHEMA)
    assert fake.argv[fake.argv.index("--sandbox") + 1] == "read-only"
    assert "--ephemeral" in fake.argv and "--skip-git-repo-check" in fake.argv
    assert fake.argv[-1] == "-"
    assert seen["workdir_exists"] is True and seen["schema"] == SCHEMA
    assert not Path(str(seen["workdir"])).exists()  # noqa: ASYNC240 - cleaned up afterwards
    assert "PROMPT" in fake.stdin and "SYS" in fake.stdin and "PROMPT" not in " ".join(fake.argv)


async def test_codex_real_limit_capture_raises_limit_error_with_reset_time():
    fake = FakeRunner(ProcResult(1, fixture_text("codex_limit.jsonl"), ""))
    with pytest.raises(LLMLimitError) as e:
        await CodexCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert e.value.reset_at is not None and (e.value.reset_at.hour, e.value.reset_at.minute) == (
        3,
        38,
    )


async def test_codex_schema_violation_raises_output_error():
    fake = FakeRunner(ProcResult(0, codex_success_events(), ""), write_last_message('{"ok": 1}'))
    with pytest.raises(LLMOutputError):
        await CodexCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)


async def test_codex_exit_zero_without_last_message_raises_output_error():
    fake = FakeRunner(ProcResult(0, codex_success_events(), ""))
    with pytest.raises(LLMOutputError):
        await CodexCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)


async def test_codex_nonzero_exit_without_limit_raises_unavailable():
    fake = FakeRunner(ProcResult(1, "", "error: not logged in"))
    with pytest.raises(LLMUnavailableError) as e:
        await CodexCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert "not logged in" in str(e.value)


# ── Antigravity ────────────────────────────────────────────────────────────────


async def test_agy_real_capture_parses_structured_output_and_usage():
    fake = FakeRunner(ProcResult(0, fixture_text("agy_ok.jsonl"), ""))
    r = await AgyCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert r.data == {"ok": True} and r.backend == "agy"
    assert r.input_tokens == 12561 and r.output_tokens == 148


async def test_agy_sends_one_user_event_on_stdin_and_no_prompt_flag():
    fake = FakeRunner(ProcResult(0, fixture_text("agy_ok.jsonl"), ""))
    await AgyCLIBackend(runner=fake).complete_json(
        system="SYS", prompt='say "hi"\nplease', schema=SCHEMA
    )
    lines = fake.stdin.splitlines()
    assert len(lines) == 1
    event = json.loads(lines[0])
    assert event["event"] == "user"
    assert event["message"]["content"] == 'SYS\n\nsay "hi"\nplease'
    assert "-p" not in fake.argv and "--print" not in fake.argv and "--prompt" not in fake.argv
    assert fake.argv[fake.argv.index("--input-format") + 1] == "stream-json"
    assert fake.argv[fake.argv.index("--output-format") + 1] == "stream-json"
    assert "--dangerously-skip-permissions" not in fake.argv


async def test_agy_error_status_with_limit_text_raises_limit_error():
    out = agy_result(
        status="ERROR", error="quota exceeded, try again at 5:00 PM", structured_output=None
    )
    fake = FakeRunner(ProcResult(1, out, ""))
    with pytest.raises(LLMLimitError) as e:
        await AgyCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert e.value.reset_at is not None and e.value.reset_at.hour == 17


async def test_agy_authentication_required_raises_unavailable():
    fake = FakeRunner(ProcResult(1, "", "authentication required"))
    with pytest.raises(LLMUnavailableError):
        await AgyCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)


async def test_agy_schema_violation_raises_output_error():
    out = agy_result(structured_output={"ok": "yes"}, response='{"ok": "yes"}')
    fake = FakeRunner(ProcResult(0, out, ""))
    with pytest.raises(LLMOutputError):
        await AgyCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)


async def test_agy_output_without_result_event_raises_output_error():
    lines = fixture_text("agy_ok.jsonl").splitlines()[:-1]
    fake = FakeRunner(ProcResult(0, "\n".join(lines) + "\n", ""))
    with pytest.raises(LLMOutputError):
        await AgyCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)


async def test_claude_real_success_capture_parses_structured_output_and_usage():
    fake = FakeRunner(ProcResult(0, fixture_text("claude_ok.json"), ""))
    r = await ClaudeCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert r.data == {"ok": True}
    assert r.input_tokens == 4203 and r.output_tokens == 100


async def test_codex_real_success_capture_parses_last_message_and_usage():
    fake = FakeRunner(
        ProcResult(0, fixture_text("codex_ok.jsonl"), ""), write_last_message('{"ok":true}')
    )
    r = await CodexCLIBackend(runner=fake).complete_json(system="s", prompt="p", schema=SCHEMA)
    assert r.data == {"ok": True}
    assert r.input_tokens == 19442 and r.output_tokens == 39
