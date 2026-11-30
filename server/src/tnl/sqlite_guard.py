"""Refuse a SQLite build that can corrupt a WAL database.

SQLite 3.7.0 to 3.51.2 has the "WAL-reset bug": with two or more connections on one
file, in separate threads or processes, a checkpoint that overlaps a commit can leave
part of a transaction out of the database file. It is fixed in 3.51.3, and in the
backports 3.44.6 and 3.50.7. Source: https://sqlite.org/wal.html, section 11.

This application opens several connections to one WAL database, so it must not run
on an affected build.
"""

from __future__ import annotations

import sqlite3

FIRST_FIXED = (3, 51, 3)
# Maintenance branches that received the fix: (major, minor) -> first fixed patch.
BACKPORTS = {(3, 44): 6, (3, 50): 7}


class UnsafeSQLiteError(RuntimeError):
    """The linked SQLite can corrupt a WAL database under concurrent use."""


def has_wal_reset_fix(version: tuple[int, int, int]) -> bool:
    if version >= FIRST_FIXED:
        return True
    patch = BACKPORTS.get(version[:2])
    return patch is not None and version[2] >= patch


def require_wal_safe(version: tuple[int, int, int] | None = None) -> None:
    """Raise :class:`UnsafeSQLiteError` unless the SQLite in use has the WAL-reset fix."""
    found = version if version is not None else sqlite3.sqlite_version_info
    if not has_wal_reset_fix(found):
        shown = ".".join(str(part) for part in found)
        raise UnsafeSQLiteError(
            f"This Python links SQLite {shown}, which has the WAL-reset corruption bug. "
            "Use a build with SQLite 3.51.3 or later (or 3.44.6+, 3.50.7+): "
            "run `uv python install` in server/ and `uv sync`."
        )
