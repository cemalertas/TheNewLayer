import sys
from datetime import datetime

import pytest

from tnl.llm import proc
from tnl.llm.base import (
    LLMOutputError,
    LLMTimeoutError,
    LLMUnavailableError,
    extract_json,
    looks_like_limit,
    parse_reset_time,
)
from tnl.llm.proc import run_cli

ECHO = (
    "import sys; sys.stdout.reconfigure(encoding='utf-8'); "
    "sys.stdout.write(sys.stdin.buffer.read().decode('utf-8'))"
)


async def test_stdin_roundtrip_is_utf8_and_long():
    text = "ünïcödé µW 測試 " * 4000  # > 32,000 chars
    r = await run_cli([sys.executable, "-c", ECHO], text, 30)
    assert r.returncode == 0 and r.stdout == text


async def test_timeout_raises_and_kills_child():
    with pytest.raises(LLMTimeoutError):
        await run_cli([sys.executable, "-c", "import time; time.sleep(30)"], "", 0.5)


async def test_missing_executable_raises_unavailable():
    with pytest.raises(LLMUnavailableError) as e:
        await run_cli(["definitely-not-a-real-cli"], "", 5)
    assert "definitely-not-a-real-cli" in str(e.value)


async def test_nonzero_exit_is_returned_not_raised():
    r = await run_cli(
        [sys.executable, "-c", "import sys; sys.stderr.write('boom'); sys.exit(3)"], "", 30
    )
    assert r.returncode == 3 and "boom" in r.stderr


def test_cmd_shim_is_wrapped_on_windows(monkeypatch):
    monkeypatch.setattr(proc.shutil, "which", lambda n: r"C:\x\codex.cmd")
    monkeypatch.setattr(proc.sys, "platform", "win32")
    assert proc.resolve_argv(["codex", "exec"])[:2] == ["cmd", "/c"]


def test_exe_is_not_wrapped(monkeypatch):
    monkeypatch.setattr(proc.shutil, "which", lambda n: r"C:\x\claude.exe")
    monkeypatch.setattr(proc.sys, "platform", "win32")
    assert proc.resolve_argv(["claude", "-p"]) == [r"C:\x\claude.exe", "-p"]


def test_extract_json_ignores_ansi_and_banner():
    assert extract_json('\x1b[33mwarn\x1b[0m\nnote\n{"ok": true}\n') == {"ok": True}


def test_extract_json_reads_fenced_block():
    assert extract_json('Here you go:\n```json\n{"ok": false}\n```\n') == {"ok": False}


def test_extract_json_raises_on_prose():
    with pytest.raises(LLMOutputError):
        extract_json("I could not do that.")


def test_extract_json_raises_on_truncated_object():
    with pytest.raises(LLMOutputError):
        extract_json('{"results": [{"id": "a"}, {"id": ')


def test_parse_reset_time_codex_wording_with_date():
    now = datetime(2026, 11, 29, 23, 21)
    text = "You've hit your usage limit. Upgrade to Pro ... or try again at Nov 30th, 2026 3:38 AM."
    assert parse_reset_time(text, now) == datetime(2026, 11, 30, 3, 38)


def test_parse_reset_time_time_only_rolls_to_next_day():
    now = datetime(2026, 11, 29, 23, 21)
    assert parse_reset_time("try again at 3:38 AM.", now) == datetime(2026, 11, 30, 3, 38)


def test_parse_reset_time_time_only_later_today():
    now = datetime(2026, 11, 30, 0, 44)
    assert parse_reset_time("try again at 3:38 AM.", now) == datetime(2026, 11, 30, 3, 38)


def test_parse_reset_time_unknown_wording_is_none():
    assert parse_reset_time("limit reached, come back later", datetime(2026, 1, 1)) is None


def test_looks_like_limit_matches_curly_apostrophe_wording():
    assert looks_like_limit("You’ve hit your usage limit. Upgrade to Pro") is True
    assert looks_like_limit("Failed to authenticate: OAuth session expired") is False
