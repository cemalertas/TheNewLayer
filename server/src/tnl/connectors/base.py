"""The connector contract: what every source connector provides and how it pages.

A connector turns a source's answers into :class:`~tnl.ingest.Page` objects. It never writes
to the database: ``run_source`` stores each page, with its cursor, resume and validators, in
one transaction. The paging rules P1 to P9 of the plan (Task 7) hold for every connector.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable, Collection, Iterable, Mapping
from datetime import datetime
from typing import Any, Protocol

from tnl.config import Settings
from tnl.fetch.client import Fetcher
from tnl.ingest import Page, RawRecord, Rejected

__all__ = [
    "CONNECTORS",
    "Connector",
    "Page",
    "RawRecord",
    "Rejected",
    "SourceError",
    "convert_rows",
    "raise_if_every_partition_failed",
    "register",
]

# Longer reasons are cut; the start (exception type and message) is kept.
MAX_REASON_CHARS = 2000


class SourceError(Exception):
    """The source answered, but not usably (a renamed field, an error document, ...)."""


def convert_rows(
    rows: Iterable[Mapping[str, Any]], to_record: Callable[[Mapping[str, Any]], RawRecord]
) -> tuple[list[RawRecord], list[Rejected]]:
    """Convert each row; a row that raises becomes a ``Rejected`` with the whole row (P9).

    The other rows of the page are kept.
    """
    records: list[RawRecord] = []
    rejected: list[Rejected] = []
    for row in rows:
        try:
            records.append(to_record(row))
        except Exception as exc:
            reason = f"{type(exc).__name__}: {exc}"[:MAX_REASON_CHARS]
            rejected.append(Rejected(reason=reason, raw=row))
    return records, rejected


def raise_if_every_partition_failed(attempted: Collection[str], failed: Collection[str]) -> None:
    """P8 addendum: call after yielding the warning pages of a partitioned run.

    When every partition the run attempted failed, the run is a failure, not a partial run.
    """
    tried = set(attempted)
    if tried and tried <= set(failed):
        raise SourceError(f"every partition failed: {', '.join(sorted(tried))}")


class Connector(Protocol):
    name: str
    snapshot: bool  # True: no cursor; a poll that was missed cannot be made up

    def to_record(self, raw: Mapping[str, Any]) -> RawRecord: ...

    def pages(
        self,
        *,
        config: Mapping[str, Any],
        cursor: Mapping[str, Any] | None,
        resume: Mapping[str, Any] | None,
        fetcher: Fetcher,
        now: datetime,
        settings: Settings,
    ) -> AsyncIterator[Page]: ...


CONNECTORS: dict[str, Connector] = {}


def register(connector: Connector) -> None:
    """Make ``connector`` available under its name; a second one with that name is refused."""
    existing = CONNECTORS.get(connector.name)
    if existing is not None and existing is not connector:
        raise ValueError(f"a connector named {connector.name} is registered already")
    CONNECTORS[connector.name] = connector
