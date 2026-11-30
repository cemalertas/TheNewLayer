"""The ingest restart proof: a real ``tnl sources run selftest --inline`` is killed mid-run.

The second run goes on from the saved resume. Every identity ends up stored exactly once,
the killed run is closed as interrupted, and the source ends with its cursor set and no
resume left.
"""

from __future__ import annotations

import os
import subprocess
import sys
import time
from collections import Counter
from pathlib import Path

from sqlalchemy import func, select

from tnl.db import Database
from tnl.db.models import Item, ItemId, ItemSource, Source, SourceRun

PAGES = 30
PER_PAGE = 20
TIMEOUT_S = 120.0
# Exit code of a command that found the instance lock held (tnl.worker).
LOCKED = 3


def _tnl(args: list[str], log: Path, env: dict[str, str]) -> subprocess.Popen[bytes]:
    """Start ``tnl`` as this Python itself, so that a kill hits the run and not a wrapper."""
    code = f"from tnl.cli import main; raise SystemExit(main({args!r}))"
    with log.open("ab") as out:
        return subprocess.Popen(
            [sys.executable, "-c", code], stdout=out, stderr=subprocess.STDOUT, env=env
        )


def _items(db: Database) -> int:
    try:
        with db.read() as s:
            return int(s.scalar(select(func.count()).select_from(Item)) or 0)
    except Exception:  # the schema is not there yet
        return 0


def test_kill_during_ingest_stores_each_identity_once(tmp_path: Path) -> None:
    path = tmp_path / "tnl.db"
    log = tmp_path / "tnl.log"
    # Settings come from tmp_path too: nothing here reads or writes the owner's server/var.
    env = {**os.environ, "TNL_DATA_DIR": str(tmp_path), "TNL_SELFTEST": "1"}
    args = ["sources", "run", "selftest", "--inline", "--db", str(path)]

    first = _tnl(args, log, env)
    db: Database | None = None
    try:
        deadline = time.monotonic() + TIMEOUT_S
        killed_at = None
        while time.monotonic() < deadline and first.poll() is None:
            if db is None and path.exists():
                db = Database(path)
            stored = _items(db) if db is not None else 0
            if 5 * PER_PAGE <= stored <= 20 * PER_PAGE:
                first.kill()
                killed_at = stored
                break
            time.sleep(0.02)
        first.wait(timeout=TIMEOUT_S)
        assert killed_at is not None, f"the run ended before it could be killed\n{log.read_text()}"
        assert db is not None
        with db.read() as s:  # what the killed run committed
            saved = s.scalar(select(Source.resume).where(Source.key == "selftest"))
            first_pages = s.scalar(select(SourceRun.pages).order_by(SourceRun.id).limit(1))
        assert saved is not None and first_pages is not None
        assert saved["page"] == first_pages  # the resume names the page after the last stored

        # Windows frees a dead process's file lock after a while (see test_restart.py).
        for _ in range(50):
            code = _tnl(args, log, env).wait(timeout=TIMEOUT_S)
            if code != LOCKED:
                break
            time.sleep(0.1)
        assert code == 0, log.read_text()

        with db.read() as s:
            items = s.scalar(select(func.count()).select_from(Item))
            links = s.scalar(select(func.count()).select_from(ItemSource))
            arxiv = s.execute(
                select(ItemId.value, ItemId.item_id).where(ItemId.scheme == "arxiv")
            ).all()
            runs = s.execute(
                select(
                    SourceRun.outcome, SourceRun.error, SourceRun.complete, SourceRun.pages
                ).order_by(SourceRun.id)
            ).all()
            cursor, resume = s.execute(
                select(Source.cursor, Source.resume).where(Source.key == "selftest")
            ).one()
    finally:
        if first.poll() is None:
            first.kill()
            first.wait(timeout=TIMEOUT_S)
        if db is not None:
            db.dispose()

    total = PAGES * PER_PAGE
    assert items == total
    assert links == total
    expected = {f"9901.{n:05d}" for n in range(total)}
    assert {value for value, _ in arxiv} == expected
    assert len(arxiv) == total
    assert set(Counter(item_id for _, item_id in arxiv).values()) == {1}
    assert [tuple(r) for r in runs] == [
        ("failed", "interrupted", False, first_pages),
        # The restarted run went on from the saved resume: it read only the pages left.
        ("ok", None, True, PAGES - first_pages),
    ]
    assert resume is None
    assert cursor == {"done": True}
