from __future__ import annotations

import sqlite3
import threading
from pathlib import Path

import pytest
from sqlalchemy import text
from sqlalchemy.exc import OperationalError

from tnl.clock import utcnow
from tnl.db import Database, run_db
from tnl.sqlite_guard import UnsafeSQLiteError


def _db(tmp_path: Path, **kw: bool) -> Database:
    db = Database(tmp_path / "t.db", **kw)
    with db.write() as s:
        s.execute(text("CREATE TABLE IF NOT EXISTS t (id INTEGER PRIMARY KEY, v TEXT)"))
    return db


def test_utcnow_is_aware_utc() -> None:
    now = utcnow()
    assert now.tzinfo is not None
    assert now.utcoffset().total_seconds() == 0  # type: ignore[union-attr]


def test_guard_runs_before_the_file_is_created(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom() -> None:
        raise UnsafeSQLiteError("x")

    monkeypatch.setattr("tnl.db.require_wal_safe", boom)
    with pytest.raises(UnsafeSQLiteError):
        Database(tmp_path / "a.db")
    assert not (tmp_path / "a.db").exists()


def test_pragmas(tmp_path: Path) -> None:
    db = _db(tmp_path)
    for ctx in (db.write, db.read):
        with ctx() as s:
            assert s.execute(text("PRAGMA journal_mode")).scalar() == "wal"
            assert s.execute(text("PRAGMA foreign_keys")).scalar() == 1
            assert s.execute(text("PRAGMA busy_timeout")).scalar() == 5000
            assert s.execute(text("PRAGMA synchronous")).scalar() == 1
    db.dispose()


def test_vec_loads_and_extension_loading_is_off_again(tmp_path: Path) -> None:
    db = _db(tmp_path)
    assert db.vec_available is True
    with db.read() as s:
        assert s.execute(text("SELECT vec_version()")).scalar()
        with pytest.raises(OperationalError):
            s.execute(text("SELECT load_extension('nothing')"))
    db.dispose()


def test_vec_failure_is_recorded_not_raised(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import sqlite_vec

    def fail(conn: sqlite3.Connection) -> None:
        raise sqlite3.OperationalError("no extension")

    monkeypatch.setattr(sqlite_vec, "load", fail)
    db = _db(tmp_path)
    assert db.vec_available is False
    db.dispose()


def test_load_vec_false_skips_the_extension(tmp_path: Path) -> None:
    db = _db(tmp_path, load_vec=False)
    assert db.vec_available is False
    db.dispose()


def test_eight_threads_write_without_lock_errors(tmp_path: Path) -> None:
    db = _db(tmp_path)
    errors: list[BaseException] = []

    def work(n: int) -> None:
        try:
            for i in range(100):
                with db.write() as s:
                    s.execute(text("INSERT INTO t (v) VALUES (:v)"), {"v": f"{n}-{i}"})
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)

    threads = [threading.Thread(target=work, args=(n,)) for n in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    with db.read() as s:
        assert s.execute(text("SELECT count(*) FROM t")).scalar() == 800
    db.dispose()


def test_read_session_cannot_write(tmp_path: Path) -> None:
    db = _db(tmp_path)
    with pytest.raises(OperationalError), db.read() as s:
        s.execute(text("INSERT INTO t (v) VALUES ('x')"))
    db.dispose()


def test_write_rolls_back_on_exception(tmp_path: Path) -> None:
    db = _db(tmp_path)
    with pytest.raises(RuntimeError), db.write() as s:
        s.execute(text("INSERT INTO t (v) VALUES ('x')"))
        raise RuntimeError("stop")
    with db.read() as s:
        assert s.execute(text("SELECT count(*) FROM t")).scalar() == 0
    db.dispose()


def test_write_commits_on_exit(tmp_path: Path) -> None:
    db = _db(tmp_path)
    with db.write() as s:
        s.execute(text("INSERT INTO t (v) VALUES ('x')"))
    with db.read() as s:
        assert s.execute(text("SELECT count(*) FROM t")).scalar() == 1
    db.dispose()


def test_reader_is_not_blocked_by_an_open_write(tmp_path: Path) -> None:
    db = _db(tmp_path)
    with db.write() as w:
        w.execute(text("INSERT INTO t (v) VALUES ('pending')"))
        with db.read() as r:
            assert r.execute(text("SELECT count(*) FROM t")).scalar() == 0
    with db.read() as r:
        assert r.execute(text("SELECT count(*) FROM t")).scalar() == 1
    db.dispose()


async def test_run_db_runs_off_the_loop(tmp_path: Path) -> None:
    db = _db(tmp_path)

    def insert() -> int:
        with db.write() as s:
            s.execute(text("INSERT INTO t (v) VALUES ('a')"))
            return int(s.execute(text("SELECT count(*) FROM t")).scalar_one())

    assert await run_db(insert) == 1
    db.dispose()
