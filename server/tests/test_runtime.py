from __future__ import annotations

import os
import subprocess
import sys
from collections.abc import Iterator
from dataclasses import replace
from datetime import timedelta
from pathlib import Path

import pytest
from sqlalchemy import select

from tests.conftest import NOW
from tnl import cli, events, queue
from tnl import runtime as runtime_module
from tnl.clock import utcnow
from tnl.config import Settings
from tnl.db import Database
from tnl.db.migrate import upgrade
from tnl.db.models import Schedule, WorkJob
from tnl.fetch.client import Fetcher
from tnl.runtime import (
    InstanceRunningError,
    Runtime,
    all_schedules,
    build_runtime,
    instance_lock,
)


def _settings(data_dir: Path, db_path: Path | None = None) -> Settings:
    return Settings(data_dir=data_dir, db_path=db_path or data_dir / "tnl.db")


@pytest.fixture
def runtime(tmp_path: Path) -> Iterator[Runtime]:
    built = build_runtime(_settings(tmp_path))
    yield built
    built.db.dispose()


def _leased_by_a_dead_owner(path: Path) -> int:
    db = Database(path)
    try:
        upgrade(db)
        with db.write() as s:
            payload = {"token": "t", "sleep_s": 0}
            job_id = queue.enqueue(s, "selftest.mark", payload, now=utcnow())
            assert job_id is not None
            assert [j.id for j in queue.claim(s, owner="dead", now=utcnow())] == [job_id]
    finally:
        db.dispose()
    return job_id


def _row(db: Database, job_id: int) -> WorkJob:
    with db.read() as s:
        row = s.get(WorkJob, job_id)
        assert row is not None
        s.expunge(row)
        return row


def test_second_instance_is_refused(tmp_path: Path) -> None:
    path = tmp_path / "tnl.db"
    with instance_lock(path):
        with pytest.raises(InstanceRunningError, match=r"tnl\.db\.lock"):
            with instance_lock(path):
                pass
    with instance_lock(path):  # released when the holder ends
        pass


def test_lock_follows_the_database_not_the_data_folder(tmp_path: Path) -> None:
    db_path = tmp_path / "shared" / "tnl.db"
    first = _settings(tmp_path / "a", db_path)
    # The same file, spelled through another folder.
    second = _settings(tmp_path / "b", tmp_path / "b" / ".." / "shared" / "tnl.db")
    with instance_lock(first.db_path):
        with pytest.raises(InstanceRunningError):
            with instance_lock(second.db_path):
                pass
    other = _settings(tmp_path / "a", tmp_path / "a" / "tnl.db")
    with instance_lock(first.db_path), instance_lock(other.db_path):
        pass  # another database is another instance


def test_queue_run_exits_3_while_another_instance_holds_the_lock(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "tnl.db"
    with instance_lock(path):
        assert cli.main(["queue", "run", "--db", str(path)]) == 3
    assert "tnl.db.lock" in capsys.readouterr().err
    assert not path.exists()  # refused before it touched the database


def test_recover_releases_leases_of_a_dead_owner(tmp_path: Path) -> None:
    job_id = _leased_by_a_dead_owner(tmp_path / "tnl.db")
    built = build_runtime(_settings(tmp_path))
    try:
        built.recover()
        row = _row(built.db, job_id)
        assert row.state == "queued"
        assert row.lease_owner is None
        assert row.interrupts == 1
        assert row.attempts == 0
    finally:
        built.db.dispose()


def test_build_runtime_does_not_recover(tmp_path: Path) -> None:
    job_id = _leased_by_a_dead_owner(tmp_path / "tnl.db")
    built = build_runtime(_settings(tmp_path))
    try:
        row = _row(built.db, job_id)
        assert row.state == "leased"
        assert row.lease_owner == "dead"
        assert row.interrupts == 0
    finally:
        built.db.dispose()


def test_runtime_syncs_one_combined_schedule_list(tmp_path: Path) -> None:
    path = tmp_path / "tnl.db"
    db = Database(path)
    upgrade(db)
    with db.write() as s:
        s.add(
            Schedule(
                key="gone",
                job_kind="k",
                payload={},
                interval_s=60,
                next_run_at=NOW,
                enabled=True,
            )
        )
    db.dispose()

    built = build_runtime(_settings(tmp_path))
    try:
        with built.db.read() as s:
            wanted = all_schedules(built, s)
            rows = {r.key: (r.enabled, r.next_run_at) for r in s.scalars(select(Schedule))}
        keys = {spec.key for spec in wanted}
        assert "events.prune" in keys
        assert {k for k, (enabled, _) in rows.items() if enabled} == keys
        assert rows["gone"][0] is False
        prune = next(spec for spec in wanted if spec.key == "events.prune")
        assert (prune.job_kind, prune.interval_s) == ("events.prune", 3600)
        assert {spec.job_kind for spec in wanted} <= set(built.handlers)
        assert "selftest.mark" in built.handlers
        first_next = rows["events.prune"][1]
    finally:
        built.db.dispose()

    again = build_runtime(_settings(tmp_path))
    try:
        with again.db.read() as s:
            stmt = select(Schedule.next_run_at).where(Schedule.key == "events.prune")
            assert s.scalars(stmt).one() == first_next
    finally:
        again.db.dispose()


async def test_events_prune_handler_prunes(runtime: Runtime) -> None:
    with runtime.db.write() as s:
        events.emit(s, "old", {}, now=utcnow() - timedelta(days=2))
        events.emit(s, "new", {}, now=utcnow())
        queue.enqueue(s, "events.prune", {}, now=utcnow())
    assert await runtime.worker.run_until_idle() == 1
    with runtime.db.read() as s:
        assert [e.type for e in events.read_since(s, 0)] == ["new"]


def test_read_only_commands_do_not_migrate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "tnl.db"
    assert cli.main(["queue", "counts", "--db", str(path)]) != 0
    assert not path.exists()
    Database(path).dispose()  # a file with no schema
    assert cli.main(["queue", "counts", "--db", str(path)]) != 0
    assert cli.main(["queue", "selftest", "--jobs", "2", "--sleep", "0", "--db", str(path)]) != 0
    assert "tnl db upgrade" in capsys.readouterr().out
    db = Database(path)
    try:
        with db.read() as s:
            tables = s.connection().exec_driver_sql(
                "SELECT name FROM sqlite_master WHERE type = 'table'"
            )
            assert [r[0] for r in tables] == []
    finally:
        db.dispose()


def test_read_only_commands_take_no_lock(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    path = tmp_path / "tnl.db"
    db = Database(path)
    upgrade(db)
    db.dispose()
    with instance_lock(path):  # a server runs
        assert (
            cli.main(["queue", "selftest", "--jobs", "3", "--sleep", "0", "--db", str(path)]) == 0
        )
        assert cli.main(["queue", "counts", "--db", str(path)]) == 0
    out = capsys.readouterr().out
    assert "selftest.mark" in out
    db = Database(path)
    try:
        with db.read() as s:
            assert queue.counts(s) == {
                "selftest.mark": {"queued": 3, "leased": 0, "done": 0, "dead": 0}
            }
    finally:
        db.dispose()


def _tnl_command(args: list[str]) -> list[str]:
    return [sys.executable, "-c", f"from tnl.cli import main; raise SystemExit(main({args!r}))"]


def test_instance_lock_holds_between_real_processes(tmp_path: Path) -> None:
    path = tmp_path / "tnl.db"
    env = {**os.environ, "TNL_DATA_DIR": str(tmp_path)}
    holder_code = "\n".join(
        [
            "import sys",
            "from pathlib import Path",
            "from tnl.runtime import instance_lock",
            f"with instance_lock(Path({str(path)!r})):",
            "    print('locked', flush=True)",
            "    sys.stdin.read()",  # holds the lock until the test closes its stdin
        ]
    )
    holder = subprocess.Popen(
        [sys.executable, "-c", holder_code],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        env=env,
    )
    try:
        assert holder.stdout is not None and holder.stdin is not None
        assert holder.stdout.readline().strip() == b"locked"
        second = subprocess.run(
            _tnl_command(["queue", "run", "--db", str(path)]),
            capture_output=True,
            text=True,
            timeout=60,
            env=env,
        )
        assert second.returncode == 3, second.stdout + second.stderr
        assert f"{path.resolve()}.lock" in second.stderr
        assert not path.exists()  # refused before it touched the database
        holder.stdin.close()
        assert holder.wait(timeout=30) == 0
    finally:
        if holder.poll() is None:
            holder.kill()
            holder.wait(timeout=30)
    third = subprocess.run(
        _tnl_command(["queue", "run", "--db", str(path)]),
        capture_output=True,
        text=True,
        timeout=60,
        env=env,
    )
    assert third.returncode == 0, third.stdout + third.stderr
    assert "0 jobs finished" in third.stdout


def test_runtime_has_a_fetcher_built_from_the_database_and_the_github_token(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    seen: dict[str, object] = {}

    def build(**options: object) -> Fetcher:
        seen.update(options)
        return Fetcher(**options)  # type: ignore[arg-type]

    monkeypatch.setattr(runtime_module, "Fetcher", build)
    built = build_runtime(replace(_settings(tmp_path), github_token="tok-1"))
    try:
        assert isinstance(built.fetcher, Fetcher)
        assert seen["db"] is built.db
        assert seen["github_token"] == "tok-1"
    finally:
        built.db.dispose()


async def test_runtime_aclose_closes_the_fetcher(runtime: Runtime) -> None:
    assert not runtime.fetcher.client.is_closed
    await runtime.aclose()
    assert runtime.fetcher.client.is_closed
    assert runtime.fetcher.strict_client.is_closed


def test_queue_run_closes_the_fetcher_when_it_shuts_down(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    built: list[Fetcher] = []

    def build(**options: object) -> Fetcher:
        built.append(Fetcher(**options))  # type: ignore[arg-type]
        return built[-1]

    monkeypatch.setattr(runtime_module, "Fetcher", build)
    assert cli.main(["queue", "run", "--db", str(tmp_path / "tnl.db")]) == 0
    assert len(built) == 1
    assert built[0].client.is_closed


def test_runtime_has_a_governor_that_holds_the_billing_gate(runtime: Runtime) -> None:
    by_name = {s.backend: s for s in runtime.governor.status()}
    assert by_name["claude"].cap.enabled is False
    assert by_name["codex"].cap.daily_calls == 5
