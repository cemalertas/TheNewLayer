"""Live progress over Server-Sent Events, with replay from the event outbox."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from functools import partial
from typing import Annotated

from fastapi import APIRouter, Header, Query
from fastapi.sse import EventSourceResponse, ServerSentEvent

from tnl import events
from tnl.api.deps import RuntimeDep
from tnl.db import Database, run_db

router = APIRouter(prefix="/api", tags=["events"])


def _plan(db: Database, last_id: int | None) -> tuple[int, bool]:
    """Where to continue from, and whether the client has missed pruned events."""
    with db.read() as s:
        oldest, newest = events.bounds(s)
    if last_id is None:
        return newest, False
    if oldest > 0 and last_id < oldest - 1:
        return newest, True
    return last_id, False


def _read(db: Database, last_id: int) -> list[ServerSentEvent]:
    with db.read() as s:
        rows = events.read_since(s, last_id)
        return [ServerSentEvent(id=str(r.id), event=r.type, data=r.data) for r in rows]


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
            await asyncio.sleep(poll_s)


def _parse_id(value: str | int | None) -> int | None:
    if value is None:
        return None
    try:
        return max(int(value), 0)
    except ValueError:
        return None


@router.get("/events", include_in_schema=False, response_class=EventSourceResponse)
async def get_events(
    runtime: RuntimeDep,
    since: Annotated[int | None, Query()] = None,
    last_event_id: Annotated[str | None, Header()] = None,
) -> AsyncIterator[ServerSentEvent]:
    """The Last-Event-ID header wins over ``since``; with neither, only new events."""
    header = _parse_id(last_event_id)
    async for sse in event_stream(runtime.db, header if header is not None else since):
        yield sse
