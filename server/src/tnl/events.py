"""The event outbox: rows written in the same transaction as the change they report.

The SSE stream (Task 20) reads them by id. Ids are AUTOINCREMENT, so a pruned id is never
given to a newer event and a client's last id always means "everything up to here".
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, Result, delete, func, insert, or_, select
from sqlalchemy.orm import Session

from tnl.db.models import Event


def emit(s: Session, type: str, data: dict[str, Any], *, now: datetime) -> None:
    """Add one event in the caller's transaction; it is rolled back with it."""
    s.execute(insert(Event).values(at=now, type=type, data=data))


def read_since(s: Session, last_id: int, *, limit: int = 500) -> list[Event]:
    """The events after ``last_id``, oldest first, at most ``limit`` of them."""
    stmt = select(Event).where(Event.id > last_id).order_by(Event.id).limit(limit)
    return list(s.scalars(stmt))


def bounds(s: Session) -> tuple[int, int]:
    """(oldest id, newest id) of the kept events; (0, 0) when there are none."""
    oldest, newest = s.execute(select(func.min(Event.id), func.max(Event.id))).one()
    if oldest is None or newest is None:
        return (0, 0)
    return (int(oldest), int(newest))


def prune(s: Session, *, now: datetime, keep_hours: int = 24, keep_rows: int = 20_000) -> int:
    """Delete events older than ``keep_hours`` and all but the newest ``keep_rows``.

    Both are limits: an event survives only while it is recent and among the newest rows.
    Returns the number of rows deleted.
    """
    cutoff = now - timedelta(hours=keep_hours)
    if keep_rows <= 0:
        return _rowcount(s.execute(delete(Event)))
    # The id of the keep_rows-th newest event; NULL when there are fewer rows than that.
    floor = (
        select(Event.id).order_by(Event.id.desc()).limit(1).offset(keep_rows - 1)
    ).scalar_subquery()
    stmt = delete(Event).where(or_(Event.at < cutoff, Event.id < func.coalesce(floor, 0)))
    return _rowcount(s.execute(stmt))


def _rowcount(result: Result[Any]) -> int:
    return cast(CursorResult[Any], result).rowcount
