from __future__ import annotations

from datetime import timedelta

import pytest

from tests.conftest import NOW
from tnl import events
from tnl.db import Database


def test_emit_rolls_back_with_its_transaction(db: Database) -> None:
    with db.write() as s:
        events.emit(s, "kept", {"n": 1}, now=NOW)
    with pytest.raises(RuntimeError), db.write() as s:
        events.emit(s, "lost", {"n": 2}, now=NOW)
        assert [e.type for e in events.read_since(s, 0)] == ["kept", "lost"]
        raise RuntimeError("roll back")
    with db.read() as s:
        [event] = events.read_since(s, 0)
        assert (event.type, event.data, event.at) == ("kept", {"n": 1}, NOW)


def test_read_since_is_ordered_and_bounded(db: Database) -> None:
    with db.write() as s:
        for n in range(7):
            events.emit(s, "t", {"n": n}, now=NOW)
    with db.read() as s:
        every = events.read_since(s, 0)
        assert [e.data["n"] for e in every] == list(range(7))
        ids = [e.id for e in every]
        assert ids == sorted(ids)
        page = events.read_since(s, ids[1], limit=3)
        assert [e.id for e in page] == ids[2:5]
        assert events.read_since(s, ids[-1]) == []


def test_bounds(db: Database) -> None:
    with db.read() as s:
        assert events.bounds(s) == (0, 0)
    with db.write() as s:
        for n in range(3):
            events.emit(s, "t", {"n": n}, now=NOW)
        ids = [e.id for e in events.read_since(s, 0)]
        assert events.bounds(s) == (ids[0], ids[-1])


def test_prune_keeps_recent_rows(db: Database) -> None:
    with db.write() as s:
        for hours_ago in (30, 25, 23, 1):
            events.emit(s, "t", {"h": hours_ago}, now=NOW - timedelta(hours=hours_ago))
        assert events.prune(s, now=NOW, keep_hours=24) == 2
        assert [e.data["h"] for e in events.read_since(s, 0)] == [23, 1]
        assert events.prune(s, now=NOW, keep_hours=24) == 0


def test_prune_keeps_at_most_keep_rows(db: Database) -> None:
    with db.write() as s:
        for n in range(5):
            events.emit(s, "t", {"n": n}, now=NOW)
        newest = events.bounds(s)[1]
        assert events.prune(s, now=NOW, keep_rows=2) == 3
        assert [e.data["n"] for e in events.read_since(s, 0)] == [3, 4]
        assert events.bounds(s)[1] == newest


def test_ids_are_not_reused_after_a_full_prune(db: Database) -> None:
    with db.write() as s:
        events.emit(s, "t", {}, now=NOW - timedelta(hours=30))
        newest = events.bounds(s)[1]
        assert events.prune(s, now=NOW) == 1
        assert events.bounds(s) == (0, 0)
        events.emit(s, "t", {}, now=NOW)
        # AUTOINCREMENT: a client's last id never points at a newer event.
        assert events.bounds(s) == (newest + 1, newest + 1)
