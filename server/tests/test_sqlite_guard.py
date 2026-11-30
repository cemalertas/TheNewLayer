"""SQLite's WAL-reset bug: every version from 3.7.0 to 3.51.2 can corrupt a WAL database
when two connections write or checkpoint at the same instant. Fixed in 3.51.3, with
backports 3.44.6 and 3.50.7 (https://sqlite.org/wal.html, section 11)."""

from __future__ import annotations

import sqlite3

import pytest

from tnl.sqlite_guard import UnsafeSQLiteError, has_wal_reset_fix, require_wal_safe


@pytest.mark.parametrize(
    "version",
    [(3, 51, 3), (3, 51, 4), (3, 52, 0), (3, 54, 1), (4, 0, 0), (3, 50, 7), (3, 50, 8), (3, 44, 6)],
)
def test_fixed_versions_are_accepted(version: tuple[int, int, int]):
    assert has_wal_reset_fix(version)


@pytest.mark.parametrize(
    "version",
    [(3, 49, 1), (3, 51, 2), (3, 50, 6), (3, 50, 4), (3, 44, 5), (3, 45, 0), (3, 7, 0)],
)
def test_affected_versions_are_refused(version: tuple[int, int, int]):
    assert not has_wal_reset_fix(version)


def test_require_names_the_version_and_the_fix():
    with pytest.raises(UnsafeSQLiteError) as error:
        require_wal_safe((3, 49, 1))
    assert "3.49.1" in str(error.value) and "3.51.3" in str(error.value)


def test_require_passes_silently_on_a_fixed_version():
    require_wal_safe((3, 51, 3))


def test_this_interpreter_links_a_fixed_sqlite():
    """The project's own Python must be safe to open a WAL database with."""
    assert has_wal_reset_fix(sqlite3.sqlite_version_info)
