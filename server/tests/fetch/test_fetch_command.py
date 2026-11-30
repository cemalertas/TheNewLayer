from __future__ import annotations

import json
from pathlib import Path

import httpx
import pytest

from tnl import cli
from tnl.fetch import client as client_module
from tnl.fetch.client import Fetcher, HostPolicy

Handler = httpx.MockTransport


@pytest.fixture
def data_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The command reads settings; point them at an empty folder so it can show it stays empty."""
    folder = tmp_path / "data"
    folder.mkdir()
    monkeypatch.setenv("TNL_DATA_DIR", str(folder))
    monkeypatch.delenv("TNL_GITHUB_TOKEN", raising=False)
    return folder


def serve(
    monkeypatch: pytest.MonkeyPatch, handler: httpx.MockTransport | None = None, **kw: object
) -> list[httpx.Request]:
    seen: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, content=b"\x00raw bytes\xff", headers={"x-test": "yes"})

    transport = handler or httpx.MockTransport(answer)

    def build(**options: object) -> Fetcher:
        return Fetcher(transport=transport, policies={"example.test": HostPolicy(0.0)}, **options)  # type: ignore[arg-type]

    monkeypatch.setattr(client_module, "Fetcher", build)
    return seen


def test_fetch_is_a_registered_command() -> None:
    assert "tnl.fetch.client" in cli.COMMAND_MODULES
    assert cli.main(["fetch", "--help"]) == 0


def test_out_saves_the_raw_body(
    data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen = serve(monkeypatch)
    out = tmp_path / "captures" / "page.bin"
    assert cli.main(["fetch", "https://example.test/a?q=1", "--out", str(out)]) == 0
    assert out.read_bytes() == b"\x00raw bytes\xff"
    assert seen[0].method == "GET"
    assert seen[0].headers["user-agent"] == "tnl/0.1"
    assert "saved 11 bytes" in capsys.readouterr().out


def test_post_json_sends_the_file_content(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen = serve(monkeypatch)
    body = tmp_path / "body.json"
    body.write_text(json.dumps({"query": "pump"}), encoding="utf-8")
    out = tmp_path / "answer.bin"
    assert (
        cli.main(["fetch", "https://example.test/s", "--post-json", str(body), "--out", str(out)])
        == 0
    )
    assert seen[0].method == "POST"
    assert json.loads(seen[0].content) == {"query": "pump"}


def test_head_prints_status_and_headers_and_saves_nothing(
    data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    seen = serve(monkeypatch)
    assert cli.main(["fetch", "https://example.test/a", "--head"]) == 0
    printed = capsys.readouterr().out
    assert printed.splitlines()[0] == "HTTP 200"
    assert "x-test: yes" in printed
    assert seen[0].method == "HEAD"


@pytest.mark.parametrize(
    "args",
    [["https://example.test/a"], ["https://example.test/a", "--head", "--out", "x"]],
)
def test_exactly_one_of_out_and_head(
    data_dir: Path, args: list[str], capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["fetch", *args]) == 2
    assert "exactly one of" in capsys.readouterr().err


def test_a_failed_fetch_exits_1_and_hides_secrets(
    data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    serve(monkeypatch, httpx.MockTransport(lambda r: httpx.Response(403)))
    out = tmp_path / "x.bin"
    assert cli.main(["fetch", "https://example.test/a?key=SECRET", "--out", str(out)]) == 1
    err = capsys.readouterr().err
    assert "http_error" in err
    assert "SECRET" not in err
    assert not out.exists()


def test_an_unreadable_post_file_exits_1(
    data_dir: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    serve(monkeypatch)
    args = ["fetch", "https://example.test/a", "--post-json", str(tmp_path / "missing.json")]
    assert cli.main([*args, "--out", str(tmp_path / "x.bin")]) == 1
    assert "fetch failed" in capsys.readouterr().err


def test_fetch_neither_migrates_nor_locks_nor_creates_the_database(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    serve(monkeypatch)
    assert cli.main(["fetch", "https://example.test/a", "--out", str(tmp_path / "x.bin")]) == 0
    assert list(data_dir.iterdir()) == []  # no tnl.db, no tnl.db.lock


def test_fetch_passes_the_configured_github_token_to_the_fetcher(
    data_dir: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TNL_GITHUB_TOKEN", "tok-xyz")
    seen: dict[str, object] = {}
    transport = httpx.MockTransport(lambda r: httpx.Response(200, text="x"))

    def build(**options: object) -> Fetcher:
        seen.update(options)
        return Fetcher(transport=transport, policies={"api.github.com": HostPolicy(0.0)}, **options)  # type: ignore[arg-type]

    monkeypatch.setattr(client_module, "Fetcher", build)
    assert cli.main(["fetch", "https://api.github.com/user", "--out", str(tmp_path / "x")]) == 0
    assert seen == {"github_token": "tok-xyz"}
