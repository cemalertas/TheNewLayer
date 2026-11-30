from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime
from pathlib import Path

import pytest

from tnl.db import Database
from tnl.db.migrate import upgrade

NOW = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def db(tmp_path: Path) -> Iterator[Database]:
    """A migrated database in ``tmp_path``; never the owner's real one."""
    database = Database(tmp_path / "tnl.db")
    upgrade(database)
    yield database
    database.dispose()
