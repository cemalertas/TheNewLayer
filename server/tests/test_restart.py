"""The restart proof: a real worker process is killed in the middle of a job and started again.

Nothing may be lost and nothing may be done twice: every job ends ``done``, and every token
gets exactly one ``selftest.done`` event, although at least one job really ran twice.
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
from tnl.db.models import Event, WorkJob

JOBS = 40
TIMEOUT_S = 120.0
# Exit code of a command that found the instance lock held (tnl.worker).
LOCKED = 3


def _tnl(args: list[str], log: Path, env: dict[str, str]) -> subprocess.Popen[bytes]:
    """Start ``tnl`` as this Python itself, so that a kill hits the worker and not a wrapper."""
    code = f"from tnl.cli import main; raise SystemExit(main({args!r}))"
    with log.open("ab") as out:
        return subprocess.Popen(
            [sys.executable, "-c", code], stdout=out, stderr=subprocess.STDOUT, env=env
        )


def _run(args: list[str], log: Path, env: dict[str, str]) -> int:
    return _tnl(args, log, env).wait(timeout=TIMEOUT_S)


def _event_counts(db: Database) -> Counter[str]:
    with db.read() as s:
        rows = s.execute(
            select(Event.type, func.count())
            .where(Event.type.in_(("selftest.start", "selftest.done")))
            .group_by(Event.type)
        ).all()
    return Counter({kind: n for kind, n in rows})


def test_kill_and_restart_loses_and_duplicates_nothing(tmp_path: Path) -> None:
    path = tmp_path / "tnl.db"
    log = tmp_path / "tnl.log"
    # Settings come from tmp_path too: nothing here reads or writes the owner's server/var.
    env = {**os.environ, "TNL_DATA_DIR": str(tmp_path)}
    db_args = ["--db", str(path)]

    # The exit code is taken first: an assertion on the call itself would print ``env``.
    code = _run(["db", "upgrade", *db_args], log, env)
    assert code == 0, log.read_text()
    code = _run(["queue", "selftest", "--jobs", str(JOBS), "--sleep", "0.5", *db_args], log, env)
    assert code == 0, log.read_text()

    db = Database(path)
    try:
        worker = _tnl(["queue", "run", *db_args], log, env)
        deadline = time.monotonic() + TIMEOUT_S
        killed_at: Counter[str] | None = None
        while time.monotonic() < deadline and worker.poll() is None:
            seen = _event_counts(db)
            if seen["selftest.done"] >= 4 and seen["selftest.start"] > seen["selftest.done"]:
                worker.kill()  # a job is inside its sleep
                killed_at = seen
                break
            time.sleep(0.02)
        worker.wait(timeout=TIMEOUT_S)
        assert killed_at is not None, (
            f"the worker ended before it could be killed\n{log.read_text()}"
        )

        # Windows frees a dead process's file lock "after a time that depends on available
        # system resources" (LockFileEx), so a restart that still finds it held tries again.
        for _ in range(50):
            code = _run(["queue", "run", *db_args], log, env)
            if code != LOCKED:
                break
            time.sleep(0.1)
        assert code == 0, log.read_text()

        with db.read() as s:
            jobs = s.execute(
                select(WorkJob.state, WorkJob.interrupts, WorkJob.payload, WorkJob.kind)
            ).all()
            done_tokens = Counter(
                e.data["token"]
                for e in s.scalars(select(Event).where(Event.type == "selftest.done"))
            )
            starts = s.scalar(
                select(func.count()).select_from(Event).where(Event.type == "selftest.start")
            )
    finally:
        db.dispose()

    assert len(jobs) == JOBS
    assert {j.kind for j in jobs} == {"selftest.mark"}
    assert Counter(j.state for j in jobs) == Counter({"done": JOBS})
    tokens = {j.payload["token"] for j in jobs}
    assert len(tokens) == JOBS
    assert set(done_tokens) == tokens
    assert set(done_tokens.values()) == {1}
    assert starts is not None and starts >= JOBS + 1  # a job really ran twice
    assert max(j.interrupts for j in jobs) >= 1
