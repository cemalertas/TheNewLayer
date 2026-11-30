"""Migrations (Alembic, run on a connection of the application's own ``Database``) and the
integrity check behind ``tnl db upgrade`` and ``tnl db check``.

Alembic never opens an engine of its own: ``upgrade`` hands it the connection of a write
session, so the WAL guard has already run, the write lock is held and the whole migration is
one ``BEGIN IMMEDIATE`` transaction.
"""

from __future__ import annotations

import argparse
import sqlite3
import sys
from datetime import datetime
from pathlib import Path
from typing import Any

from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import Connection, func, select, text

from tnl import cli
from tnl.clock import utcnow
from tnl.config import load_settings
from tnl.db import Database
from tnl.db.models import SourceRun, WorkJob
from tnl.sqlite_guard import UnsafeSQLiteError

MIGRATIONS_DIR = Path(__file__).resolve().parents[1] / "migrations"

# The full-text and vector indexes are created by raw SQL in the migration, together with their
# shadow tables; Alembic's comparison must not see them (or its own version table).
_IGNORED_TABLE_PREFIXES = ("items_fts", "item_vec")


def include_object(
    obj: Any, name: str | None, type_: str, reflected: bool, compare_to: Any
) -> bool:
    """Alembic filter: leave out the virtual tables, their shadow tables and ``alembic_version``."""
    if type_ == "table" and name is not None:
        return name != "alembic_version" and not name.startswith(_IGNORED_TABLE_PREFIXES)
    return True


def _config(connection: Connection | None = None) -> Config:
    config = Config()
    config.set_main_option("script_location", str(MIGRATIONS_DIR).replace("%", "%%"))
    if connection is not None:
        config.attributes["connection"] = connection
    return config


def head_revision() -> str:
    head = ScriptDirectory.from_config(_config()).get_current_head()
    if head is None:
        raise RuntimeError(f"no migrations found in {MIGRATIONS_DIR}")
    return head


def _current_revision(connection: Connection) -> str | None:
    return MigrationContext.configure(connection).get_current_revision()


def _user_tables(connection: Connection) -> set[str]:
    rows = connection.execute(text("SELECT name FROM sqlite_master WHERE type = 'table'"))
    return {r[0] for r in rows if not r[0].startswith("sqlite_")}


def _backup(db: Database, backup_dir: Path, revision: str | None) -> Path:
    """Copy the database file (consistent, with ``VACUUM INTO``) before a migration changes it."""
    backup_dir.mkdir(parents=True, exist_ok=True)
    stamp = utcnow().strftime("%Y%m%dT%H%M%S%fZ")
    target = backup_dir / f"{db.path.stem}-{revision or 'none'}-{stamp}.db"
    conn = sqlite3.connect(db.path)
    try:
        if db.vec_available:  # the copy replays the schema, which names the vec0 module
            import sqlite_vec

            conn.enable_load_extension(True)
            try:
                sqlite_vec.load(conn)
            finally:
                conn.enable_load_extension(False)
        conn.execute("VACUUM INTO ?", (str(target),))
    finally:
        conn.close()
    return target


def upgrade(db: Database, *, backup_dir: Path | None = None) -> str:
    """Bring the schema to the newest revision and return that revision.

    A database that already holds tables is copied into ``backup_dir`` (default: ``backups``
    beside the file) first, but only when a migration is pending.
    """
    head = head_revision()
    with db.read() as session:
        connection = session.connection()
        current = _current_revision(connection)
        non_empty = bool(_user_tables(connection) - {"alembic_version"})
    if current != head and non_empty:
        _backup(db, backup_dir or db.path.parent / "backups", current)
    with db.write() as session:
        command.upgrade(_config(session.connection()), "head")
    return head


def check(db: Database, *, now: datetime) -> list[str]:
    """Problems found in the data: an empty list means none. Changes nothing."""
    head = head_revision()
    problems: list[str] = []
    with db.read() as session:
        connection = session.connection()
        current = _current_revision(connection)
        if current != head:
            return [
                f"the database is at revision {current or 'none'}, the code expects {head}: "
                "run `tnl db upgrade`"
            ]
        tables = _user_tables(connection)

        items = session.scalar(text("SELECT count(*) FROM items")) or 0
        indexed = session.scalar(text("SELECT count(*) FROM items_fts_docsize")) or 0
        if indexed != items:
            problems.append(f"the search index holds {indexed} rows but items has {items}")

        if "item_vec" in tables and db.vec_available:
            orphans = session.scalar(
                text(
                    "SELECT count(*) FROM item_vec "
                    "WHERE item_id NOT IN (SELECT item_id FROM embeddings)"
                )
            )
            if orphans:
                problems.append(f"item_vec has {orphans} rows without an embeddings row")

        expired = session.scalar(
            select(func.count())
            .select_from(WorkJob)
            .where(WorkJob.state == "leased", WorkJob.lease_until < now)
        )
        if expired:
            problems.append(f"{expired} leased jobs have a lease that is past")

        running = session.scalar(
            select(func.count()).select_from(SourceRun).where(SourceRun.outcome == "running")
        )
        if running:
            problems.append(f"{running} source runs are still running")
    return problems


def _configure(parser: argparse.ArgumentParser) -> None:
    actions = parser.add_subparsers(dest="db_command", required=True)
    for name, help_text in (
        ("upgrade", "create or migrate the database to the newest schema"),
        ("check", "report integrity problems in the database"),
    ):
        sub = actions.add_parser(name, help=help_text)
        sub.add_argument("--db", type=Path, default=None, help="database file (default: settings)")


def _handle(namespace: argparse.Namespace) -> int:
    path: Path = namespace.db or load_settings().db_path
    if namespace.db_command == "check" and not path.is_file():
        print(f"no database at {path}")
        return 1
    try:
        db = Database(path)
    except UnsafeSQLiteError as exc:
        print(exc, file=sys.stderr)
        return 1
    try:
        if namespace.db_command == "upgrade":
            print(f"database at revision {upgrade(db)}: {path}")
            return 0
        problems = check(db, now=utcnow())
        for problem in problems:
            print(problem)
        return 1 if problems else 0
    finally:
        db.dispose()


cli.register("db", "upgrade or check the database", _handle, _configure)
