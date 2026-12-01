"""Live progress over Server-Sent Events, with replay from the event outbox."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import suppress
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Header, Query, Request
from fastapi.sse import EventSourceResponse, ServerSentEvent
from sqlalchemy import text
from sqlalchemy.orm import Session

from tnl import events
from tnl.api.deps import RuntimeDep
from tnl.db import Database, run_db

router = APIRouter(prefix="/api", tags=["events"])


def _high_water(s: Session) -> int:
    """The highest event id ever given (AUTOINCREMENT), kept even when every row is pruned."""
    seq = s.execute(text("SELECT seq FROM sqlite_sequence WHERE name = 'events'")).scalar()
    return int(seq or 0)


def _plan(db: Database, last_id: int | None) -> tuple[int, bool]:
    """Where to continue from, and whether the client holds an id the database cannot account for.

    Reset when ``last_id`` is below the oldest kept id minus one (pruned events were missed),
    below the high-water mark of an empty table (all of them pruned), or above the high-water
    mark (the database was replaced or restored).
    """
    with db.read() as s:
        oldest, newest = events.bounds(s)
        high = max(_high_water(s), newest)
    if last_id is None:
        return newest, False
    if oldest > 0:
        stale = last_id < oldest - 1
    else:
        stale = last_id < high
    if stale or last_id > high:
        return newest, True
    return last_id, False


def _read(db: Database, last_id: int) -> list[ServerSentEvent]:
    with db.read() as s:
        rows = events.read_since(s, last_id)
        return [ServerSentEvent(id=str(r.id), event=r.type, data=r.data) for r in rows]


async def _nap(stop: asyncio.Event | None, seconds: float) -> None:
    """Sleep ``seconds``, or less when ``stop`` is set meanwhile."""
    if stop is None:
        await asyncio.sleep(seconds)
        return
    with suppress(TimeoutError):
        await asyncio.wait_for(stop.wait(), timeout=seconds)


async def event_stream(
    db: Database,
    last_id: int | None,
    *,
    poll_s: float = 0.5,
    stop: asyncio.Event | None = None,
) -> AsyncIterator[ServerSentEvent]:
    """Yield the events after ``last_id`` (none: after the newest), then new ones as they come.

    A ``last_id`` older than the oldest kept event yields one ``reset`` first: the client
    refetches its state. The stream ends when ``stop`` is set; a client that disconnects
    cancels it.
    """
    position, missed = await run_db(lambda: _plan(db, last_id))
    if missed:
        yield ServerSentEvent(event="reset", data={})
    while stop is None or not stop.is_set():
        batch = await run_db(partial(_read, db, position))
        for sse in batch:
            position = int(sse.id or position)
            yield sse
        if not batch:
            await _nap(stop, poll_s)


def _parse_id(value: str | int | None) -> int | None:
    if value is None:
        return None
    try:
        return max(int(value), 0)
    except ValueError:
        return None


@router.get("/events", include_in_schema=False, response_class=EventSourceResponse)
async def get_events(
    request: Request,
    runtime: RuntimeDep,
    since: Annotated[int | None, Query()] = None,
    last_event_id: Annotated[str | None, Header()] = None,
) -> AsyncIterator[ServerSentEvent]:
    """The Last-Event-ID header wins over ``since``; with neither, only new events."""
    header = _parse_id(last_event_id)
    async for sse in event_stream(
        runtime.db,
        header if header is not None else since,
        stop=getattr(request.app.state, "stop", None),
    ):
        yield sse
