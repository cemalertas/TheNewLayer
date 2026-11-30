"""The database layer: one SQLite file, one writer at a time, any number of readers.

Two engines share the file. The write engine is used under a process-wide lock and opens
every transaction with ``BEGIN IMMEDIATE``, so a lock conflict shows up at the start, where
``busy_timeout`` can wait for it, and not half way through. The read engine runs with
``query_only`` and neither blocks nor is blocked by the writer (WAL).
"""

from __future__ import annotations

import asyncio
import sqlite3
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from sqlalchemy import Engine, create_engine, event
from sqlalchemy.orm import Session, sessionmaker

from tnl.sqlite_guard import require_wal_safe


class Database:
    def __init__(self, path: Path, *, load_vec: bool = True) -> None:
        require_wal_safe()  # before any file or engine exists
        path.parent.mkdir(parents=True, exist_ok=True)
        self.path = path
        self.vec_available = load_vec
        self._write_lock = threading.Lock()
        self._write_engine = self._make_engine(path, writer=True)
        self._read_engine = self._make_engine(path, writer=False)
        self._write_factory = sessionmaker(self._write_engine, expire_on_commit=False)
        self._read_factory = sessionmaker(self._read_engine, expire_on_commit=False)
        # Open one connection now: it creates the file in WAL mode and settles vec_available.
        with self._write_engine.connect():
            pass

    def _make_engine(self, path: Path, *, writer: bool) -> Engine:
        engine = create_engine(f"sqlite:///{path}")

        @event.listens_for(engine, "connect")
        def on_connect(dbapi_connection: sqlite3.Connection, _record: Any) -> None:
            # pysqlite's own transaction handling is off so that the "begin" hook below
            # issues the only BEGIN (SQLAlchemy's documented recipe for explicit BEGIN).
            dbapi_connection.isolation_level = None
            cursor = dbapi_connection.cursor()
            try:
                cursor.execute("PRAGMA journal_mode=WAL")
                cursor.execute("PRAGMA foreign_keys=ON")
                cursor.execute("PRAGMA busy_timeout=5000")
                cursor.execute("PRAGMA synchronous=NORMAL")
                if not writer:
                    cursor.execute("PRAGMA query_only=ON")
            finally:
                cursor.close()
            if self.vec_available:
                self._load_vec(dbapi_connection)

        @event.listens_for(engine, "begin")
        def on_begin(connection: Any) -> None:
            connection.exec_driver_sql("BEGIN IMMEDIATE" if writer else "BEGIN")

        return engine

    def _load_vec(self, conn: sqlite3.Connection) -> None:
        """Load sqlite-vec into this connection; a failure is recorded, not raised."""
        try:
            import sqlite_vec

            conn.enable_load_extension(True)
            try:
                sqlite_vec.load(conn)
            finally:
                conn.enable_load_extension(False)
        except Exception:
            self.vec_available = False

    @contextmanager
    def read(self) -> Iterator[Session]:
        session = self._read_factory()
        try:
            yield session
        finally:
            session.rollback()
            session.close()

    @contextmanager
    def write(self) -> Iterator[Session]:
        with self._write_lock:
            session = self._write_factory()
            try:
                yield session
                session.commit()
            except BaseException:
                session.rollback()
                raise
            finally:
                session.close()

    def copy_to(self, target: Path) -> None:
        """Write a consistent copy of the database to ``target`` (which must not exist).

        Takes the write lock, so no writer runs during the copy; the connection is one of the
        write engine's, with the pragmas and sqlite-vec already set. ``VACUUM INTO`` cannot run
        inside a transaction, and none is open on a raw pool connection.
        """
        with self._write_lock:
            raw = self._write_engine.raw_connection()
            try:
                raw.driver_connection.execute("VACUUM INTO ?", (str(target),))  # type: ignore[union-attr]
            finally:
                raw.close()

    def dispose(self) -> None:
        self._write_engine.dispose()
        self._read_engine.dispose()


async def run_db[T](fn: Callable[[], T]) -> T:
    """Run blocking database work off the event loop."""
    return await asyncio.to_thread(fn)
