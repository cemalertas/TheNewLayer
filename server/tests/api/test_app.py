"""The application itself: host check, the web build, health, the lifespan and `tnl serve`."""

from __future__ import annotations

import asyncio
import signal
import time
from collections.abc import Callable
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select, update

from tests.api.conftest import Seed
from tnl import cli, queue
from tnl import serve as serve_module
from tnl.api import app as app_module
from tnl.api.app import NO_BUILD_PAGE, create_app
from tnl.clock import utcnow
from tnl.db.models import Schedule, Source, SourceRun, WorkJob
from tnl.runtime import Runtime, instance_lock
from tnl.worker import EXIT_LOCKED


def test_foreign_host_header_is_refused(client: TestClient) -> None:
    refused = client.get("/api/health", headers={"Host": "evil.example"})
    assert refused.status_code == 400
    assert client.get("/api/health", headers={"Host": "localhost:8600"}).status_code == 200
    assert client.get("/api/health", headers={"Host": "127.0.0.1:8600"}).status_code == 200


def test_a_state_changing_request_from_a_foreign_origin_is_refused(
    client: TestClient, runtime: Runtime
) -> None:
    # Final review finding 14: a page on another localhost port could post a bodyless form
    # that queues a run or clears a governor pause.
    port = runtime.settings.port
    for origin in ("http://127.0.0.1:9999", "http://evil.example", "null"):
        for path in ("/api/sources/arxiv/run", "/api/llm/claude/resume"):
            refused = client.post(path, headers={"Origin": origin})
            assert refused.status_code == 403, (origin, path)
        state = client.post("/api/sources/arxiv/state", json={"state": "paused"},
                            headers={"Origin": origin})  # fmt: skip
        assert state.status_code == 403
    # The app's own origins, the Vite dev server's and a request without Origin pass.
    for origin in (f"http://127.0.0.1:{port}", f"http://localhost:{port}", "http://localhost:5173"):
        assert client.post("/api/sources/arxiv/run", headers={"Origin": origin}).status_code == 202
    assert client.post("/api/sources/arxiv/run").status_code == 202
    # A read is never refused for its Origin.
    assert client.get("/api/health", headers={"Origin": "http://evil.example"}).status_code == 200


def test_there_is_no_cors(client: TestClient) -> None:
    response = client.get("/api/health", headers={"Origin": "http://evil.example"})
    assert "access-control-allow-origin" not in response.headers


def test_health_describes_the_instance(client: TestClient, seed: Seed) -> None:
    body = client.get("/api/health").json()
    assert body["sqlite_version"]
    assert isinstance(body["vec_available"], bool)
    assert set(body["versions"]) == {"tnl", "python", "fastapi"}
    assert body["queue"] == {}
    assert body["embedder"]["items_missing"] == 0
    assert body["embedder"]["model"]
    assert body["background"] is False


def test_root_without_a_build_explains_how_to_build(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_module, "web_dist", lambda: tmp_path / "no-such-dist")
    response = client.get("/")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/html")
    assert response.text == NO_BUILD_PAGE
    assert "npm run build" in response.text
    other = client.get("/inbox")
    assert other.text == NO_BUILD_PAGE


def test_root_with_a_build_serves_it_and_falls_back_to_index(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dist = tmp_path / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text("<html>app</html>", encoding="utf-8")
    (dist / "assets" / "app.js").write_text("console.log(1)", encoding="utf-8")
    (tmp_path / "secret.txt").write_text("not for the web", encoding="utf-8")
    monkeypatch.setattr(app_module, "web_dist", lambda: dist)
    assert client.get("/").text == "<html>app</html>"
    assert client.get("/assets/app.js").text == "console.log(1)"
    assert client.get("/inbox/42").text == "<html>app</html>"  # the web app routes it
    assert client.get("/../secret.txt").text == "<html>app</html>"
    assert "not for the web" not in client.get("/%2e%2e/secret.txt").text


def test_unknown_api_path_is_404_not_the_web_app(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    dist = tmp_path / "dist"
    dist.mkdir()
    (dist / "index.html").write_text("<html>app</html>", encoding="utf-8")
    monkeypatch.setattr(app_module, "web_dist", lambda: dist)
    assert client.get("/api/nothing").status_code == 404


def test_the_application_builds_without_a_runtime() -> None:
    app = create_app(None)
    assert app.openapi()["info"]["title"] == "TheNewLayer"
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/api/items").status_code == 503


def test_stopping_the_app_leaves_no_leased_job(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_module, "STOP_GRACE_S", 0.2)
    with runtime.db.write() as s:
        s.execute(update(Schedule).values(enabled=False))  # nothing but the selftest job runs
        job_id = queue.enqueue(s, "selftest.mark", {"token": "stop", "sleep_s": 30.0}, now=utcnow())
    assert job_id is not None

    def state() -> tuple[str, str | None]:
        with runtime.db.read() as s:
            row = s.scalars(select(WorkJob).where(WorkJob.id == job_id)).one()
            return row.state, row.lease_owner

    app = create_app(runtime, run_background=True)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        assert client.get("/api/health").json()["background"] is True
        deadline = time.monotonic() + 10
        while state()[0] != "leased":
            assert time.monotonic() < deadline, "the worker never took the job"
            time.sleep(0.05)
    assert state() == ("queued", None)


def _wait_for(check: Callable[[], bool], what: str) -> None:
    deadline = time.monotonic() + 10
    while not check():
        assert time.monotonic() < deadline, what
        time.sleep(0.02)


def test_a_background_task_that_dies_shows_in_health_at_once(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Final review finding 16: the tasks were looked at only at shutdown; health said
    # "background" while intake had stopped.
    monkeypatch.setattr(app_module, "RESTART_DELAY_S", 60.0)

    async def dies(stop: asyncio.Event, *, grace_s: float = 10.0) -> None:
        raise RuntimeError("the worker broke")

    monkeypatch.setattr(runtime.worker, "run", dies)
    app = create_app(runtime, run_background=True)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        _wait_for(
            lambda: client.get("/api/health").json()["background"] is False,
            "health never said the worker had stopped",
        )


def test_a_background_task_that_dies_is_restarted(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(app_module, "RESTART_DELAY_S", 0.05)
    calls: list[int] = []
    real_run = runtime.worker.run

    async def dies_once(stop: asyncio.Event, *, grace_s: float = 10.0) -> None:
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("the worker broke")
        await real_run(stop, grace_s=grace_s)

    monkeypatch.setattr(runtime.worker, "run", dies_once)
    app = create_app(runtime, run_background=True)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        _wait_for(lambda: len(calls) == 2, "the worker was not restarted")
        _wait_for(
            lambda: client.get("/api/health").json()["background"] is True,
            "health did not come back after the restart",
        )


def test_an_unexpected_cancel_of_a_background_task_is_a_death(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Re-review, finding 16: a CancelledError from inside the worker escaped the supervisor;
    # health kept saying "background".
    monkeypatch.setattr(app_module, "RESTART_DELAY_S", 60.0)

    async def cancelled(stop: asyncio.Event, *, grace_s: float = 10.0) -> None:
        raise asyncio.CancelledError

    monkeypatch.setattr(runtime.worker, "run", cancelled)
    app = create_app(runtime, run_background=True)
    with TestClient(app, base_url="http://127.0.0.1") as client:
        _wait_for(
            lambda: client.get("/api/health").json()["background"] is False,
            "health never said the worker had stopped",
        )


def test_a_worker_restart_first_closes_the_runs_its_stop_interrupted(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    # Re-review, the new Important on restarts: the dead worker's shutdown cancels its jobs,
    # whose source runs stay "running"; the restarted worker must find them closed.
    monkeypatch.setattr(app_module, "RESTART_DELAY_S", 0.05)
    seen: list[list[str]] = []
    real_run = runtime.worker.run

    def outcomes() -> list[str]:
        with runtime.db.read() as s:
            return list(s.scalars(select(SourceRun.outcome).order_by(SourceRun.id)))

    async def dies_once(stop: asyncio.Event, *, grace_s: float = 10.0) -> None:
        if not seen:
            seen.append(outcomes())
            with runtime.db.write() as s:
                source = s.scalars(select(Source).order_by(Source.id)).first()
                assert source is not None
                s.add(
                    SourceRun(
                        source_id=source.id, job_id=None, started_at=utcnow(), finished_at=None,
                        outcome="running", pages=0, records_seen=0, items_new=0,
                        items_seen_again=0, versions=0, rejected=0, available=None,
                        window_from=None, window_to=utcnow(), error=None, complete=None,
                    )
                )  # fmt: skip
            raise RuntimeError("the worker broke while a run was going")
        seen.append(outcomes())
        await real_run(stop, grace_s=grace_s)

    monkeypatch.setattr(runtime.worker, "run", dies_once)
    app = create_app(runtime, run_background=True)
    with TestClient(app, base_url="http://127.0.0.1"):
        _wait_for(lambda: len(seen) == 2, "the worker was not restarted")
    assert "running" not in seen[1]
    with runtime.db.read() as s:
        row = s.scalars(select(SourceRun).order_by(SourceRun.id.desc())).first()
        assert row is not None and (row.outcome, row.error) == ("failed", "interrupted")


def test_tnl_serve_refuses_a_second_instance(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setenv("TNL_DATA_DIR", str(tmp_path))
    monkeypatch.delenv("TNL_DB_PATH", raising=False)
    with instance_lock(tmp_path / "tnl.db"):
        assert cli.main(["serve", "--no-worker"]) == EXIT_LOCKED
    assert "another instance" in capsys.readouterr().err


def _spy_on_stop(runtime: Runtime, monkeypatch: pytest.MonkeyPatch) -> dict[str, int]:
    calls = {"dispose": 0, "aclose": 0}
    dispose, aclose = runtime.db.dispose, runtime.aclose

    def counting_dispose() -> None:
        calls["dispose"] += 1
        dispose()

    async def counting_aclose() -> None:
        calls["aclose"] += 1
        await aclose()

    monkeypatch.setattr(runtime.db, "dispose", counting_dispose)
    monkeypatch.setattr(runtime, "aclose", counting_aclose)
    monkeypatch.setattr(serve_module, "build_runtime", lambda settings: runtime)
    return calls


def test_ctrl_c_ends_tnl_serve_with_0_and_disposes_the_database(
    runtime: Runtime, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("TNL_DATA_DIR", str(tmp_path / "other"))
    monkeypatch.delenv("TNL_DB_PATH", raising=False)
    calls = _spy_on_stop(runtime, monkeypatch)

    async def interrupted(rt: Runtime, *, run_background: bool) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(serve_module, "_serve", interrupted)
    assert cli.main(["serve", "--no-worker"]) == 0
    assert calls["dispose"] == 1


def test_serve_closes_the_runtime_even_when_the_server_is_interrupted(
    runtime: Runtime, monkeypatch: pytest.MonkeyPatch
) -> None:
    import asyncio

    calls = _spy_on_stop(runtime, monkeypatch)

    async def interrupted(self: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(serve_module._Server, "serve", interrupted)
    with pytest.raises(KeyboardInterrupt):
        asyncio.run(serve_module._serve(runtime, run_background=False))
    assert calls["aclose"] == 1


@pytest.mark.parametrize("name", ["SIGINT", "SIGTERM"])
def test_a_stop_by_signal_returns_from_the_server_and_does_not_raise_it_again(
    runtime: Runtime, name: str
) -> None:
    import uvicorn

    sig = getattr(signal, name)
    before = signal.getsignal(sig)
    server = serve_module._Server(uvicorn.Config(create_app(runtime, run_background=False)))
    with server.capture_signals():
        server.handle_exit(sig, None)  # what uvicorn's handler does when the signal arrives
    assert server.should_exit
    assert signal.getsignal(sig) is before


async def test_serve_shutdown_sets_the_app_stop_before_waiting_for_connections() -> None:
    import asyncio

    import uvicorn

    from tnl.serve import _Server

    server = _Server(uvicorn.Config(create_app(None), log_level="warning"))
    server.app_stop = asyncio.Event()
    server.servers = []
    server.lifespan = type("L", (), {"shutdown": staticmethod(lambda: asyncio.sleep(0))})()  # type: ignore[assignment]
    await server.shutdown()
    assert server.app_stop.is_set()
