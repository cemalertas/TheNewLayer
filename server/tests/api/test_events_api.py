"""The SSE stream: replay, reset, rollback safety and stopping."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path

import httpx
import pytest
from fastapi.sse import ServerSentEvent
from fastapi.testclient import TestClient

from tnl import events
from tnl.api.routes_events import event_stream
from tnl.clock import utcnow
from tnl.db import Database
from tnl.db.migrate import upgrade
from tnl.runtime import Runtime


def _emit(db: Database, n: int, *, start: int = 1) -> None:
    with db.write() as s:
        for i in range(start, start + n):
            events.emit(s, "items.stored", {"n": i}, now=utcnow())


async def _take(stream: AsyncIterator[ServerSentEvent], n: int) -> list[ServerSentEvent]:
    got: list[ServerSentEvent] = []

    async def collect() -> None:
        async for sse in stream:
            got.append(sse)
            if len(got) == n:
                return

    await asyncio.wait_for(collect(), timeout=5)
    return got


async def test_new_connection_gets_only_new_events(db: Database) -> None:
    _emit(db, 3)
    stream = event_stream(db, None, poll_s=0.01)
    task = asyncio.create_task(_take(stream, 1))
    await asyncio.sleep(0.1)
    assert not task.done()  # the old events are not replayed
    _emit(db, 1, start=4)
    got = await task
    assert [(e.id, e.event, e.data) for e in got] == [("4", "items.stored", {"n": 4})]


async def test_reconnect_replays_everything_after_last_id(db: Database) -> None:
    _emit(db, 5)
    got = await _take(event_stream(db, 2, poll_s=0.01), 3)
    assert [e.id for e in got] == ["3", "4", "5"]


async def test_replay_survives_a_restart(tmp_path: Path) -> None:
    first = Database(tmp_path / "x.db")
    upgrade(first)
    _emit(first, 4)
    first.dispose()
    second = Database(tmp_path / "x.db")
    try:
        got = await _take(event_stream(second, 1, poll_s=0.01), 3)
    finally:
        second.dispose()
    assert [e.id for e in got] == ["2", "3", "4"]


async def test_last_id_older_than_retention_sends_reset(db: Database) -> None:
    _emit(db, 5)
    with db.write() as s:
        events.prune(s, now=utcnow(), keep_rows=2)  # keeps ids 4 and 5
    stream = event_stream(db, 1, poll_s=0.01)
    task = asyncio.create_task(_take(stream, 2))
    await asyncio.sleep(0.1)
    _emit(db, 1, start=6)
    got = await task
    assert got[0].event == "reset"
    assert got[1].id == "6"  # continues from the newest, not from the pruned gap


async def test_event_of_a_rolled_back_transaction_is_never_sent(db: Database) -> None:
    stream = event_stream(db, None, poll_s=0.01)
    task = asyncio.create_task(_take(stream, 1))
    await asyncio.sleep(0.05)
    with pytest.raises(RuntimeError), db.write() as s:
        events.emit(s, "items.stored", {"n": 99}, now=utcnow())
        raise RuntimeError("rolled back")
    await asyncio.sleep(0.1)
    assert not task.done()
    _emit(db, 1)
    got = await task
    assert got[0].data == {"n": 1}


async def test_stream_ends_when_stop_is_set(db: Database) -> None:
    stop = asyncio.Event()

    async def drain() -> list[ServerSentEvent]:
        return [e async for e in event_stream(db, None, poll_s=0.01, stop=stop)]

    task = asyncio.create_task(drain())
    await asyncio.sleep(0.05)
    stop.set()
    assert await asyncio.wait_for(task, timeout=5) == []


def test_events_route_is_not_in_the_openapi_schema(client: TestClient) -> None:
    paths = client.app.openapi()["paths"]  # type: ignore[attr-defined]
    assert not any(p.startswith("/api/events") for p in paths)


def _first_event(response: httpx.Response) -> list[str]:
    lines: list[str] = []
    for line in response.iter_lines():
        if not line:
            break
        lines.append(line)
    return lines


def test_events_route_streams_with_since_and_last_event_id(
    client: TestClient, runtime: Runtime
) -> None:
    _emit(runtime.db, 3)
    with client.stream("GET", "/api/events?since=1") as r:
        assert r.headers["content-type"].startswith("text/event-stream")
        assert "id: 2" in _first_event(r)
    with client.stream("GET", "/api/events?since=0", headers={"Last-Event-ID": "2"}) as r:
        assert "id: 3" in _first_event(r)  # the header wins over `since`
