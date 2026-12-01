"""The CPSC recalls connector: one list from the recall date, one page."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from tests.conftest import NOW
from tests.connectors.support import drain, fixture, make_fetcher, pages_of
from tnl import intake
from tnl.config import Settings
from tnl.connectors import CONNECTORS
from tnl.connectors.base import SourceError
from tnl.connectors.cpsc import CpscConnector, parse
from tnl.db import Database
from tnl.db.models import DemandEvidence, Item, RejectedRecord, Source
from tnl.fetch.client import BudgetExhaustedError, FetchError
from tnl.ids import ids_from_text
from tnl.ingest import Page
from tnl.registry import load_registry

HOST = "www.saferproducts.gov"
TODAY = NOW.date()
YESTERDAY = TODAY - timedelta(days=1)


def day(offset: int) -> date:
    return TODAY + timedelta(days=offset)


def recall(n: int, when: date, **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "RecallID": 11000 + n,
        "RecallNumber": f"27{n:03d}",
        "RecallDate": f"{when.isoformat()}T00:00:00",
        "Description": f"This recall involves product {n}.",
        "URL": f"https://cpsc.gov/Recalls/2027/Product-{n}-Recalled",
        "Title": f"Product {n} Recalled Due to Fire Hazard",
        "Hazards": [{"Name": f"Product {n} can overheat and catch fire.", "HazardType": ""}],
        "Injuries": [{"Name": "None reported"}],
    }
    row.update(extra)
    return row


class FakeCpsc:
    """``/RestWebServices/Recall``: every recall on or after ``RecallDateStart``, one list."""

    def __init__(self, recalls: list[dict[str, Any]]) -> None:
        self.recalls = recalls
        self.requests: list[httpx.Request] = []

    @property
    def starts(self) -> list[date]:
        return [date.fromisoformat(r.url.params["RecallDateStart"]) for r in self.requests]

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        start = date.fromisoformat(request.url.params["RecallDateStart"])
        rows = [r for r in self.recalls if date.fromisoformat(r["RecallDate"][:10]) >= start]
        return httpx.Response(200, json=rows)


async def drained(handler: Any, **kwargs: Any) -> tuple[list[Page], BaseException | None]:
    return await drain("cpsc_recalls", HOST, handler, **kwargs)


async def pages(handler: Any, **kwargs: Any) -> list[Page]:
    return await pages_of("cpsc_recalls", HOST, handler, **kwargs)


# --- parsing ---------------------------------------------------------------------------------


def test_parse_fixture() -> None:
    records, rejected = parse(fixture("cpsc_page.json"))
    assert rejected == []
    assert [r.external_id for r in records] == ["11078", "11077", "11079"]
    first = records[0]
    assert first.kind == "recall"
    assert first.ids == (("cpsc", "11078"),)
    assert first.url.startswith(
        "https://cpsc.gov/Recalls/2027/HOMEAL-US-Recalls-Portable-Bed-Rails"
    )
    assert first.title.startswith("HOMEAL US Recalls Portable Bed Rails Due to Risk")
    assert first.body.startswith("This recall involves HOMEAL-branded adult portable bed rails.")
    assert "\n\nHazards: The recalled bed rails violate the mandatory standard" in first.body
    assert first.body.endswith("\n\nInjuries: None reported")
    assert first.published_at == datetime(2026, 11, 25, tzinfo=UTC)
    assert first.observations == ()
    mentions = tuple(
        ("mentions", scheme, value)
        for scheme, value in ids_from_text(f"{first.title}\n{first.body}")
    )
    assert first.links == mentions
    assert first.raw is not None and first.raw["RecallNumber"] == "27104"
    assert records[1].body.endswith("including one report of an injury.")


def test_cpsc_evidence_is_the_hazard_text() -> None:
    records, _ = parse(fixture("cpsc_page.json"))
    first = records[0]
    assert first.raw is not None
    assert first.evidence is not None
    assert first.evidence.quote == first.raw["Hazards"][0]["Name"]
    assert first.evidence.author_key == "cpsc"
    assert all(r.evidence is not None and r.evidence.author_key == "cpsc" for r in records)


def test_the_first_hazard_with_a_text_is_the_evidence() -> None:
    row = recall(1, day(-1), Hazards=[{"Name": " "}, {"Name": "It burns."}, {"Name": "It shocks."}])
    ((record,), _) = parse(json.dumps([row]))
    assert record.evidence is not None and record.evidence.quote == "It burns."
    assert "Hazards: It burns.; It shocks." in record.body


def test_a_recall_without_a_hazard_text_has_no_evidence_but_is_kept() -> None:
    for hazards in ([], [{"Name": ""}], None):
        row = recall(1, day(-1), Hazards=hazards, Injuries=[])
        ((record,), rejected) = parse(json.dumps([row]))
        assert rejected == [] and record.evidence is None
        assert record.body == "This recall involves product 1."


def test_links_mention_every_id_found_in_title_and_body() -> None:
    row = recall(1, day(-1), Title="Recall linked to arXiv:2501.01234v2")
    ((record,), _) = parse(json.dumps([row]))
    wanted = ids_from_text(f"{record.title}\n{record.body}")
    assert wanted and record.links == tuple(("mentions", scheme, value) for scheme, value in wanted)


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"<html>Service unavailable</html>",
        b"null",
        b"{}",
        b'{"Message": "An error has occurred."}',
        b'{"Recalls": []}',
        b'[{"RecallID": 1, "Title": "t"',  # cut off
        b'"text"',
    ],
)
def test_missing_envelope_raises_source_error(payload: bytes) -> None:
    with pytest.raises(SourceError):
        parse(payload)


def test_error_document_raises_source_error() -> None:
    with pytest.raises(SourceError, match="An error has occurred"):
        parse(json.dumps({"Message": "An error has occurred.", "ExceptionType": "X"}))
    with pytest.raises(SourceError, match="Invalid date"):
        parse(json.dumps({"error": "Invalid date"}))


def test_bad_row_is_rejected_and_the_rest_are_kept() -> None:
    rows: list[Any] = [recall(n, day(-1)) for n in (1, 2, 3, 4, 5, 6)]
    del rows[1]["RecallID"]
    rows[2]["Title"] = ""
    rows[3]["RecallDate"] = "last week"
    rows[4]["URL"] = "ftp://example.test/x"
    rows.append("not a row")
    records, rejected = parse(json.dumps(rows))
    assert [r.external_id for r in records] == ["11001", "11006"]
    assert len(rejected) == 5
    assert rejected[0].raw["Title"] == "Product 2 Recalled Due to Fire Hazard"  # the whole row
    assert "RecallID" in rejected[0].reason
    assert "Title" in rejected[1].reason
    assert "RecallDate" in rejected[2].reason
    assert "URL" in rejected[3].reason
    assert rejected[4].raw == {"row": "not a row"}


def test_an_empty_list_is_no_row_and_no_error() -> None:
    assert parse(b"[]") == ([], [])


# --- config and registry ---------------------------------------------------------------------


async def test_a_config_error_ends_the_run_before_any_request() -> None:
    fake = FakeCpsc([])
    for config in ({"first_lookback_days": 0}, {"first_lookback_days": "7"}):
        result, error = await drained(fake, config=config)
        assert isinstance(error, SourceError) and "config error" in str(error)
        assert result == [] and fake.requests == []


def test_the_registry_row_is_valid_and_registered() -> None:
    (entry,) = [e for e in load_registry() if e.connector == "cpsc_recalls"]
    assert entry.key == "cpsc_recalls" and entry.interval_s == 24 * 3600
    assert entry.role == "problem" and "www.saferproducts.gov" in entry.hosts
    assert entry.planned is None and entry.blocked is None
    assert isinstance(CONNECTORS["cpsc_recalls"], CpscConnector)


# --- the request and the cursor --------------------------------------------------------------


async def test_request_carries_the_cursor() -> None:
    fake = FakeCpsc([recall(1, day(-2))])
    await pages(fake, cursor={"date": day(-3).isoformat()})
    (request,) = fake.requests
    assert request.url.host == HOST and request.url.path == "/RestWebServices/Recall"
    assert dict(request.url.params) == {
        "format": "json",
        "RecallDateStart": day(-17).isoformat(),  # 14 days before the cursor
    }
    assert request.headers["user-agent"] == "tnl/0.1"


async def test_first_run_looks_back_seven_days_and_the_config_can_change_it() -> None:
    fake = FakeCpsc([recall(1, day(-2))])
    await pages(fake)
    assert fake.starts == [day(-7)]
    fake = FakeCpsc([recall(1, day(-2))])
    await pages(fake, config={"first_lookback_days": 3})
    assert fake.starts == [day(-3)]


async def test_an_unreadable_cursor_is_a_first_run() -> None:
    for cursor in ({"date": "yesterday"}, {"date": 5}, {}, {"date": None}, {"date": "2026-13-45"}):
        fake = FakeCpsc([recall(1, day(-2))])
        await pages(fake, cursor=cursor)
        assert fake.starts == [day(-7)], cursor


async def test_one_page_carries_the_cursor_yesterday_and_no_resume() -> None:
    fake = FakeCpsc([recall(n, day(-n)) for n in (1, 2, 3)])
    (page,) = await pages(fake, cursor={"date": day(-5).isoformat()})
    assert len(page.records) == 3 and page.available == 3
    assert page.cursor == {"date": YESTERDAY.isoformat()} and page.resume is None


async def test_the_cursor_never_passes_yesterday_and_never_moves_back() -> None:
    fake = FakeCpsc([recall(1, TODAY), recall(2, day(5))])  # one dated today, one dated later
    (page,) = await pages(fake, cursor={"date": day(30).isoformat()})  # a cursor from the future
    assert fake.starts == [day(-15)]  # yesterday minus 14 days
    assert page.cursor == {"date": YESTERDAY.isoformat()}
    assert len(page.records) == 2  # both are stored; today is read again tomorrow
    (page,) = await pages(FakeCpsc([recall(1, YESTERDAY)]), cursor={"date": YESTERDAY.isoformat()})
    assert page.cursor == {"date": YESTERDAY.isoformat()}


async def test_a_window_that_begins_today_leaves_the_cursor_alone() -> None:
    (page,) = await pages(FakeCpsc([recall(1, TODAY)]), config={"first_lookback_days": 0.5})
    assert page.cursor is None and len(page.records) == 1


async def test_recalls_before_the_window_that_the_source_returns_anyway_are_stored() -> None:
    # The start date is the source's filter; what it answers is stored whole.
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=[recall(1, day(-90)), recall(2, day(-1))])

    (page,) = await pages(handler)
    assert [r.external_id for r in page.records] == ["11001", "11002"]


# --- an empty answer -------------------------------------------------------------------------


async def test_an_empty_list_over_many_days_is_a_warning_and_the_cursor_stays() -> None:
    (page,) = await pages(FakeCpsc([]), cursor={"date": day(-3).isoformat()})
    assert page.cursor is None and not page.records and page.available == 0
    assert "no recalls" in page.warnings[0] and "cursor stays" in page.warnings[0]
    (page,) = await pages(FakeCpsc([]))
    assert page.cursor is None and page.warnings


async def test_an_empty_list_over_a_window_of_one_day_is_believed() -> None:
    (page,) = await pages(FakeCpsc([]), config={"first_lookback_days": 1})
    assert page.warnings == () and page.cursor == {"date": YESTERDAY.isoformat()}


# --- failures --------------------------------------------------------------------------------


async def test_a_failed_request_is_an_error_of_the_run() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500)

    result, error = await drained(handler)
    assert isinstance(error, FetchError) and not isinstance(error, BudgetExhaustedError)
    assert result == []


async def test_budget_exhausted_passes_through() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, headers={"Retry-After": "600"})

    _, error = await drained(handler)
    assert isinstance(error, BudgetExhaustedError) and error.retry_in_s == 600


async def test_an_error_document_with_http_200_is_a_failure_with_no_cursor() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"Message": "An error has occurred."})

    result, error = await drained(handler, cursor={"date": day(-3).isoformat()})
    assert isinstance(error, SourceError) and "An error has occurred" in str(error)
    assert result == []


# --- end to end through run_source -----------------------------------------------------------


def add_source(db: Database) -> None:
    with db.write() as s:
        s.add(
            Source(
                key="cpsc_recalls",
                name="CPSC recalls",
                role="problem",
                connector="cpsc_recalls",
                config={},
                state="active",
                interval_s=24 * 3600,
                created_at=NOW,
                hosts=["www.saferproducts.gov", "cpsc.gov"],
            )
        )


def stored(db: Database, model: Any) -> list[Any]:
    with db.read() as s:
        rows_ = list(s.scalars(select(model)))
        s.expunge_all()
        return rows_


async def test_a_run_stores_the_recalls_with_their_evidence_and_a_second_run_adds_nothing(
    db: Database, tmp_path: Path
) -> None:
    add_source(db)
    fake = FakeCpsc([recall(n, day(-n)) for n in range(1, 6)])
    fetcher = make_fetcher(fake, HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(db, fetcher, settings, "cpsc_recalls", clock=lambda: NOW)
    assert (run.outcome, run.complete, run.items_new) == ("ok", True, 5)
    assert stored(db, Source)[0].cursor == {"date": YESTERDAY.isoformat()}
    quotes = {e.quote for e in stored(db, DemandEvidence)}
    assert quotes == {f"Product {n} can overheat and catch fire." for n in range(1, 6)}
    evidence = stored(db, DemandEvidence)[0]
    assert evidence.author_key == "cpsc" and evidence.domain == "cpsc.gov"
    assert evidence.url.startswith("https://cpsc.gov/Recalls/2027/Product-")
    again = await intake.run_source(db, fetcher, settings, "cpsc_recalls", clock=lambda: NOW)
    assert (again.outcome, again.items_new) == ("ok", 0)  # the 14 days before the cursor, again
    assert len(stored(db, Item)) == 5 and len(stored(db, DemandEvidence)) == 5
    await fetcher.aclose()


async def test_a_recall_that_cannot_be_read_is_kept_whole_and_shown(
    db: Database, tmp_path: Path
) -> None:
    add_source(db)
    bad = recall(2, day(-2))
    del bad["URL"]
    fake = FakeCpsc([recall(1, day(-1)), bad])
    fetcher = make_fetcher(fake, HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(db, fetcher, settings, "cpsc_recalls", clock=lambda: NOW)
    assert (run.outcome, run.rejected, run.items_new) == ("partial", 1, 1)
    (kept,) = stored(db, RejectedRecord)
    assert "URL" in kept.reason
    await fetcher.aclose()
