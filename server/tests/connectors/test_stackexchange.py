"""The Stack Exchange connector: questions of several sites, paged by key, without losing one."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx
import pytest
from sqlalchemy import select

from tests.conftest import NOW
from tests.connectors.support import drain, fixture, make_fetcher
from tnl import intake
from tnl.config import Settings
from tnl.connectors import CONNECTORS, stackexchange
from tnl.connectors.base import SourceError
from tnl.connectors.stackexchange import StackExchangeConnector, parse, parse_page, sites_of
from tnl.db import Database
from tnl.db.models import DemandEvidence, Item, Observation, RejectedRecord, Source, SourceRun
from tnl.fetch.client import BudgetExhaustedError, Fetcher, HostPolicy
from tnl.ids import ids_from_text, ids_from_url
from tnl.ingest import Page
from tnl.registry import load_registry
from tnl.worker import RetryLater

HOST = "api.stackexchange.com"
NOW_S = int(NOW.timestamp())
SITES = ["alpha", "beta", "gamma"]
KEY = "key-marker-stackexchange-3c1d"


def question(site: str, n: int, created: int, **extra: Any) -> dict[str, Any]:
    row: dict[str, Any] = {
        "tags": ["x"],
        "owner": {"user_id": 1000 + n, "display_name": f"user{n}"},
        "is_answered": False,
        "view_count": 10 + n,
        "answer_count": n % 3,
        "score": n % 5,
        "creation_date": created,
        "question_id": n,
        "link": f"https://{site}.stackexchange.com/questions/{n}/why-{n}",
        "title": f"Question {n} of {site}",
        "body": f"<p>Body of <b>question {n}</b></p>",
    }
    row.update(extra)
    return row


def listing(site: str, count: int, *, start: int = NOW_S - 3600, step: int = 60) -> list[Any]:
    """``count`` questions numbered from 1, ``step`` seconds apart, oldest first."""
    return [question(site, n, start + step * (n - 1)) for n in range(1, count + 1)]


class FakeSE:
    """``/2.3/questions`` per site: ``fromdate`` inclusive, ``page``, ``pagesize``, oldest first."""

    def __init__(
        self,
        sites: dict[str, list[dict[str, Any]]],
        *,
        fail: dict[str, int] | None = None,
        extra: dict[int, dict[str, Any]] | None = None,
        quota: int = 299,
    ) -> None:
        self.sites = sites
        self.fail = fail or {}
        self.extra = extra or {}  # request number (from 1) -> fields added to that answer
        self.quota = quota
        self.requests: list[httpx.Request] = []

    @property
    def seen(self) -> list[tuple[str, int, int]]:
        out = []
        for request in self.requests:
            params = request.url.params
            out.append((params["site"], int(params["fromdate"]), int(params["page"])))
        return out

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        params = request.url.params
        site = params["site"]
        if site in self.fail:
            return httpx.Response(
                self.fail[site],
                json={"error_id": 400, "error_name": "bad_parameter", "error_message": "site"},
            )
        start, page, size = int(params["fromdate"]), int(params["page"]), int(params["pagesize"])
        rows = [r for r in self.sites[site] if r["creation_date"] >= start]
        answer: dict[str, Any] = {
            "items": rows[(page - 1) * size : page * size],
            "has_more": page * size < len(rows),
            "quota_max": 300,
            "quota_remaining": self.quota,
        }
        answer.update(self.extra.get(len(self.requests), {}))
        return httpx.Response(200, json=answer)


@pytest.fixture
def small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stackexchange, "PAGE_SIZE", 5)


async def drained(handler: Any, **kwargs: Any) -> tuple[list[Page], BaseException | None]:
    config = {"sites": SITES, **kwargs.pop("config", {})}
    return await drain("stackexchange", HOST, handler, config=config, **kwargs)


async def pages(handler: Any, **kwargs: Any) -> list[Page]:
    result, error = await drained(handler, **kwargs)
    assert error is None, error
    return result


def entries(page: Page) -> dict[str, Any]:
    assert page.cursor is not None
    return dict(page.cursor["sites"])


def ids_of(page: Page) -> list[str]:
    return [r.external_id for r in page.records]


# --- parsing ---------------------------------------------------------------------------------


def test_parse_fixture() -> None:
    records, rejected = parse(fixture("se_page.json"))
    assert rejected == []
    assert [r.external_id for r in records] == [
        "electronics:774317",
        "electronics:774319",
        "electronics:774331",
    ]
    first = records[0]
    assert first.kind == "question"
    assert first.ids == (("se", "electronics:774317"),)
    assert first.url == (
        "https://electronics.stackexchange.com/questions/774317/"
        "why-does-a-resistor-generate-thermal-noise-even-when-no-external-voltage-is-appl"
    )
    assert (
        first.title
        == "Why does a resistor generate thermal noise even when no external voltage is applied?"
    )
    assert first.body.startswith("While learning about electronic circuits, I came across")
    assert "<p>" not in first.body and "\n" not in first.body
    assert first.published_at == datetime(2026, 11, 30, 0, 43, 46, tzinfo=UTC)
    assert [(o.kind, o.value_num, o.only_on_change) for o in first.observations] == [
        ("score", 3.0, True),
        ("views", 255.0, True),
        ("answers", 2.0, True),
    ]
    mentions = tuple(
        ("mentions", scheme, value)
        for scheme, value in ids_from_text(f"{first.title}\n{first.body}")
    )
    assert first.links == mentions
    assert first.evidence is not None
    assert first.evidence.author_key == "se:electronics:698486"
    assert first.evidence.quote == f"{first.title}\n\n{first.body[:1000]}"
    assert first.raw is not None and first.raw["question_id"] == 774317
    # The id is what a pasted address finds.
    assert ("se", "electronics:774317") in ids_from_url(first.url)


def test_se_title_entities_are_decoded() -> None:
    row = question(
        "alpha", 1, NOW_S, title="Why doesn&#39;t the &quot;LED&quot; &amp; R glow &lt;3.3 V?"
    )
    ((record,), _) = parse(json.dumps({"items": [row], "has_more": False}))
    assert record.title == 'Why doesn\'t the "LED" & R glow <3.3 V?'


def test_a_question_without_an_owner_has_evidence_without_an_author() -> None:
    row = question("alpha", 1, NOW_S)
    del row["owner"]
    ((record,), _) = parse(json.dumps({"items": [row], "has_more": False}))
    assert record.evidence is not None and record.evidence.author_key is None


def test_the_quote_is_the_title_and_the_first_thousand_characters() -> None:
    row = question("alpha", 1, NOW_S, body="<p>" + "word " * 1000 + "</p>")
    ((record,), _) = parse(json.dumps({"items": [row], "has_more": False}))
    assert record.evidence is not None
    assert record.evidence.quote == f"{record.title}\n\n{record.body[:1000]}"
    assert len(record.evidence.quote) < len(record.title) + 1010


def test_links_mention_every_id_found_in_title_and_body() -> None:
    row = question(
        "alpha",
        1,
        NOW_S,
        title="Port of arXiv:1706.03762 fails",
        body="<p>See https://github.com/espressif/esp-idf for the code.</p>",
    )
    ((record,), _) = parse(json.dumps({"items": [row], "has_more": False}))
    assert ("mentions", "arxiv", "1706.03762") in record.links
    assert ("mentions", "github", "espressif/esp-idf") in record.links


@pytest.mark.parametrize(
    "payload",
    [
        b"",
        b"<html>Service Unavailable</html>",
        b"[]",
        b"{}",
        b'{"items": [], "has_more": "no"}',
        b'{"items": {}, "has_more": false}',
        b'{"has_more": false, "quota_remaining": 299}',
        b'{"questions": [], "has_more": false}',
    ],
)
def test_missing_envelope_raises_source_error(payload: bytes) -> None:
    with pytest.raises(SourceError):
        parse_page(payload)


def test_error_document_raises_source_error() -> None:
    document = {
        "error_id": 502,
        "error_name": "throttle_violation",
        "error_message": "too many requests from this IP, more requests available in 39 seconds",
    }
    with pytest.raises(SourceError, match="too many requests from this IP"):
        parse_page(json.dumps(document))


def test_bad_row_is_rejected_and_the_rest_are_kept() -> None:
    bad = question("alpha", 2, NOW_S - 30)
    del bad["question_id"]
    foreign = question(
        "alpha", 3, NOW_S - 20, link="https://alpha.stackexchange.com/questions/99/x"
    )
    rows = [
        question("alpha", 1, NOW_S - 40),
        bad,
        foreign,
        "not an object",
        question("alpha", 4, NOW_S),
    ]
    records, rejected = parse(json.dumps({"items": rows, "has_more": False}))
    assert [r.external_id for r in records] == ["alpha:1", "alpha:4"]
    assert len(rejected) == 3
    assert rejected[0].raw == bad and "question_id" in rejected[0].reason
    assert rejected[2].raw == {"row": "not an object"}


def test_rows_out_of_order_are_an_error_not_a_page() -> None:
    rows = [question("alpha", 1, NOW_S), question("alpha", 2, NOW_S - 60)]
    with pytest.raises(SourceError, match="not in order"):
        parse_page(json.dumps({"items": rows, "has_more": False}))


def test_the_sites_of_the_config_are_checked() -> None:
    assert sites_of({"sites": ["electronics", "3dprinting"]}) == ["electronics", "3dprinting"]
    for config in (
        {},
        {"sites": []},
        {"sites": "electronics"},
        {"sites": ["Electronics"]},
        {"sites": ["a b"]},
        {"sites": ["a", "a"]},
        {"sites": [3]},
    ):
        with pytest.raises(SourceError, match="config error"):
            sites_of(config)


def test_the_registry_row_is_valid_and_registered() -> None:
    entry = {e.key: e for e in load_registry()}["stackexchange"]
    assert entry.role == "problem" and entry.interval_s == 6 * 3600
    assert isinstance(CONNECTORS["stackexchange"], StackExchangeConnector)
    assert sites_of(entry.config) == [
        "electronics",
        "robotics",
        "iot",
        "arduino",
        "raspberrypi",
        "engineering",
        "dsp",
        "3dprinting",
    ]
    assert "api.stackexchange.com" in entry.hosts


# --- the request -----------------------------------------------------------------------------


async def test_request_carries_the_cursor() -> None:
    fake = FakeSE({"alpha": listing("alpha", 2)})
    cursor = {"sites": {"alpha": NOW_S - 1800, "beta": 5}}
    await pages(fake, cursor=cursor, config={"sites": ["alpha"]})
    (request,) = fake.requests
    assert request.url.host == HOST and request.url.path == "/2.3/questions"
    assert dict(request.url.params) == {
        "site": "alpha",
        "order": "asc",
        "sort": "creation",
        "fromdate": str(NOW_S - 1800),
        "pagesize": "100",
        "page": "1",
        "filter": "withbody",
    }
    assert request.headers["user-agent"] == "tnl/0.1"


async def test_first_run_looks_back_seven_days_and_the_config_can_change_it() -> None:
    fake = FakeSE({"alpha": []})
    await pages(fake, config={"sites": ["alpha"]})
    assert fake.seen == [("alpha", NOW_S - 7 * 86400, 1)]
    fake = FakeSE({"alpha": []})
    await pages(fake, config={"sites": ["alpha"], "first_lookback_days": 2})
    assert fake.seen == [("alpha", NOW_S - 2 * 86400, 1)]
    pages_, error = await drained(fake, config={"first_lookback_days": 0})
    assert isinstance(error, SourceError) and "first_lookback_days" in str(error)


async def test_a_config_error_ends_the_run_before_any_request() -> None:
    fake = FakeSE({})
    pages_, error = await drain("stackexchange", HOST, fake, config={"sites": []})
    assert isinstance(error, SourceError) and pages_ == [] and fake.requests == []


async def test_se_next_request_starts_at_the_last_question_inclusive(small_pages: None) -> None:
    rows = listing("alpha", 12)  # pages of 5, 5, 4: each starts at the last question before it
    dates = [r["creation_date"] for r in rows]
    fake = FakeSE({"alpha": rows})
    result = await pages(fake, config={"sites": ["alpha"]}, cursor={"sites": {"alpha": dates[0]}})
    assert fake.seen == [("alpha", dates[0], 1), ("alpha", dates[4], 1), ("alpha", dates[8], 1)]
    assert [ids_of(p) for p in result] == [
        ["alpha:1", "alpha:2", "alpha:3", "alpha:4", "alpha:5"],
        ["alpha:5", "alpha:6", "alpha:7", "alpha:8", "alpha:9"],  # the last one, read again
        ["alpha:9", "alpha:10", "alpha:11", "alpha:12"],
    ]
    # Every page moves the entry to its last question; the last page carries no resume.
    assert [entries(p) for p in result] == [
        {"alpha": dates[4]},
        {"alpha": dates[8]},
        {"alpha": dates[11]},
    ]
    assert [p.resume for p in result] == [
        {"site": "alpha", "fromdate": dates[4], "page": 1},
        {"site": "alpha", "fromdate": dates[8], "page": 1},
        None,
    ]


async def test_se_a_full_page_of_one_second_goes_on_with_page_two(small_pages: None) -> None:
    same = [question("alpha", n, NOW_S - 600) for n in range(1, 13)]  # 12 questions, one second
    fake = FakeSE({"alpha": same})
    result = await pages(
        fake, config={"sites": ["alpha"]}, cursor={"sites": {"alpha": NOW_S - 600}}
    )
    assert fake.seen == [
        ("alpha", NOW_S - 600, 1),
        ("alpha", NOW_S - 600, 2),
        ("alpha", NOW_S - 600, 3),
    ]
    assert [len(p.records) for p in result] == [5, 5, 2]
    assert result[0].resume == {"site": "alpha", "fromdate": NOW_S - 600, "page": 2}
    assert all(entries(p) == {"alpha": NOW_S - 600} for p in result)
    assert result[2].resume is None


async def test_a_full_page_never_ends_the_read_whatever_has_more_says(small_pages: None) -> None:
    rows = listing("alpha", 5)  # exactly one full page
    fake = FakeSE({"alpha": rows}, extra={1: {"has_more": False}})
    result = await pages(fake, config={"sites": ["alpha"]})
    last = rows[4]["creation_date"]
    assert fake.seen == [("alpha", NOW_S - 7 * 86400, 1), ("alpha", last, 1)]
    assert [len(p.records) for p in result] == [5, 1]  # the last question is read again
    assert result[0].resume == {"site": "alpha", "fromdate": last, "page": 1}
    assert result[1].resume is None and entries(result[1]) == {"alpha": last}


async def test_has_more_goes_on_even_when_the_page_is_short(small_pages: None) -> None:
    rows = listing("alpha", 3)
    fake = FakeSE({"alpha": rows}, extra={1: {"has_more": True}})
    result = await pages(fake, config={"sites": ["alpha"]})
    assert len(fake.requests) == 2 and result[0].resume is not None and result[1].resume is None


async def test_an_answer_that_has_more_and_no_question_is_a_failure_of_the_site() -> None:
    fake = FakeSE({"alpha": []}, extra={1: {"has_more": True}})
    result, error = await drained(fake, config={"sites": ["alpha"]})
    assert isinstance(error, SourceError) and "every partition failed" in str(error)
    assert "more questions and lists none" in result[0].warnings[0]


async def test_a_listing_that_never_ends_is_a_failure_of_the_site_not_a_loop(
    small_pages: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(stackexchange, "MAX_SITE_PAGES", 3)

    class Endless(FakeSE):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            self.requests.append(request)
            rows = [question("alpha", n, NOW_S - 100) for n in range(1, 6)]  # one second, full
            return httpx.Response(200, json={"items": rows, "has_more": True})

    fake = Endless({})
    result, error = await drained(fake, config={"sites": ["alpha"]})
    assert isinstance(error, SourceError) and len(fake.requests) == 3
    assert [len(p.records) for p in result] == [5, 5, 5, 0]  # every page was yielded first
    assert "more than 3 pages" in result[-1].warnings[0]


# --- the cursor ------------------------------------------------------------------------------


async def test_se_a_page_copies_the_other_sites_cursor_entries_unchanged(small_pages: None) -> None:
    odd = {"x": [1, 2], "note": "not a time"}
    cursor = {"sites": {"alpha": NOW_S - 4000, "beta": 123, "gone": odd, "bad": "yesterday"}}
    fake = FakeSE({"alpha": listing("alpha", 7), "beta": [], "gamma": listing("gamma", 2)})
    result = await pages(fake, cursor=cursor)
    for page in result:
        assert page.cursor is not None
        kept = page.cursor["sites"]
        assert kept["gone"] == odd and kept["bad"] == "yesterday"  # not in the config, as stored
    first = entries(result[0])
    assert first["beta"] == 123  # not read yet
    assert first["alpha"] == listing("alpha", 7)[4]["creation_date"]
    final = entries(result[-1])
    assert set(final) == {"alpha", "beta", "gamma", "gone", "bad"}
    assert final["beta"] == 123  # read, nothing new: the entry stays


async def test_the_entry_never_moves_back_and_never_passes_now() -> None:
    answers = {
        "alpha": [question("alpha", 2, NOW_S - 100)],  # older than the entry: ignored
        "beta": [question("beta", 1, NOW_S + 5000)],  # from the future
        "gamma": [],
    }

    def handler(request: httpx.Request) -> httpx.Response:
        rows = answers[request.url.params["site"]]
        return httpx.Response(200, json={"items": rows, "has_more": False})

    cursor = {"sites": {"alpha": NOW_S - 50, "beta": NOW_S - 10, "gamma": NOW_S + 9000}}
    final = entries((await pages(handler, cursor=cursor))[-1])
    assert final == {"alpha": NOW_S - 50, "beta": NOW_S, "gamma": NOW_S}


async def test_a_cursor_from_the_future_is_not_trusted_for_the_request() -> None:
    fake = FakeSE({"alpha": []})
    await pages(fake, config={"sites": ["alpha"]}, cursor={"sites": {"alpha": NOW_S + 9000}})
    assert fake.seen == [("alpha", NOW_S, 1)]


async def test_nothing_found_on_a_first_run_leaves_the_start_of_the_window() -> None:
    fake = FakeSE({"alpha": []})
    result = await pages(fake, config={"sites": ["alpha"]})
    (page,) = result
    assert not page.records and entries(page) == {"alpha": NOW_S - 7 * 86400}
    assert page.resume is None


async def test_nothing_new_keeps_the_entry_that_was_there() -> None:
    fake = FakeSE({"alpha": []})
    (page,) = await pages(
        fake, config={"sites": ["alpha"]}, cursor={"sites": {"alpha": NOW_S - 99}}
    )
    assert entries(page) == {"alpha": NOW_S - 99}


async def test_the_last_page_of_each_site_names_the_next_one() -> None:
    fake = FakeSE({s: listing(s, 2) for s in SITES})
    result = await pages(fake)
    assert [p.resume for p in result] == [{"site": "beta"}, {"site": "gamma"}, None]


# --- resume ----------------------------------------------------------------------------------


async def test_resume_continues_where_the_last_page_stopped(small_pages: None) -> None:
    rows = listing("beta", 12)
    fake = FakeSE({s: listing(s, 3) for s in SITES} | {"beta": rows})
    full = await pages(fake)
    mid = next(
        p for p in full if p.resume and p.resume.get("site") == "beta" and "fromdate" in p.resume
    )
    fake2 = FakeSE({s: listing(s, 3) for s in SITES} | {"beta": rows})
    rest = await pages(fake2, cursor=mid.cursor, resume=mid.resume)
    assert fake2.seen[0] == ("beta", mid.resume["fromdate"], mid.resume["page"])  # type: ignore[index]
    assert all(site != "alpha" for site, _, _ in fake2.seen)  # the sites before it are not read
    assert rest[-1].resume is None


async def test_a_resume_naming_a_site_the_config_no_longer_has_is_ignored() -> None:
    fake = FakeSE({s: listing(s, 2) for s in SITES})
    await pages(fake, resume={"site": "removed", "fromdate": NOW_S - 100, "page": 2})
    assert [site for site, _, _ in fake.seen] == SITES


@pytest.mark.parametrize(
    "resume",
    [
        {"site": "beta", "fromdate": "soon", "page": 1},
        {"site": "beta", "fromdate": NOW_S + 10, "page": 1},
        {"site": "beta", "fromdate": -1, "page": 1},
        {"site": "beta", "fromdate": NOW_S - 100, "page": 0},
        {"site": "beta", "fromdate": NOW_S - 100, "page": True},
        {"site": "beta", "fromdate": NOW_S - 100},
        {"site": 7, "fromdate": NOW_S - 100, "page": 1},
        "beta",
    ],
)
async def test_a_resume_that_does_not_fit_is_ignored(resume: Any) -> None:
    fake = FakeSE({s: listing(s, 2) for s in SITES})
    await pages(fake, resume=resume)
    assert [site for site, _, _ in fake.seen] == SITES


async def test_a_resume_before_the_sites_entry_is_ignored() -> None:
    fake = FakeSE({s: listing(s, 2) for s in SITES})
    cursor = {"sites": {"beta": NOW_S - 500}}
    await pages(fake, cursor=cursor, resume={"site": "beta", "fromdate": NOW_S - 900, "page": 2})
    assert ("beta", NOW_S - 500, 1) in fake.seen and ("beta", NOW_S - 900, 2) not in fake.seen


async def test_a_resume_that_starts_a_site_skips_the_ones_before_it() -> None:
    fake = FakeSE({s: listing(s, 2) for s in SITES})
    await pages(fake, resume={"site": "gamma"})
    assert [site for site, _, _ in fake.seen] == ["gamma"]


# --- failures --------------------------------------------------------------------------------


async def test_se_one_bad_site_is_a_warning_and_keeps_its_cursor() -> None:
    fake = FakeSE({s: listing(s, 2) for s in SITES}, fail={"beta": 400})
    cursor = {"sites": {"beta": NOW_S - 777}}
    result = await pages(fake, cursor=cursor)
    assert [p.warnings != () for p in result] == [False, True, False]
    warning = result[1]
    assert "site beta" in warning.warnings[0] and "400" in warning.warnings[0]
    assert warning.cursor is None  # unchanged: the entry of beta stays as it was
    assert warning.resume == {"site": "gamma"}
    assert entries(result[2])["beta"] == NOW_S - 777
    assert ids_of(result[2]) == ["gamma:1", "gamma:2"]


async def test_a_failure_half_way_through_a_site_leaves_what_the_first_pages_read(
    small_pages: None,
) -> None:
    class Dies(FakeSE):
        def __call__(self, request: httpx.Request) -> httpx.Response:
            if len(self.requests) == 1:
                self.requests.append(request)
                return httpx.Response(503)
            return super().__call__(request)

    fake = Dies({"alpha": listing("alpha", 12), "beta": listing("beta", 1)})
    result = await pages(fake, config={"sites": ["alpha", "beta"]})
    assert len(result[0].records) == 5 and result[1].warnings
    assert result[1].cursor is None and result[1].resume == {"site": "beta"}
    assert entries(result[2])["alpha"] == entries(result[0])["alpha"]  # what page one read


async def test_a_page_that_is_not_an_answer_is_a_warning_for_its_site() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["site"] == "alpha":
            return httpx.Response(200, json={"error_id": 502, "error_message": "slow down"})
        return httpx.Response(200, json={"items": [], "has_more": False})

    result = await pages(handler)
    assert "slow down" in result[0].warnings[0]
    assert [p.warnings for p in result[1:]] == [(), ()]


async def test_every_site_failing_raises_source_error_after_the_warning_pages() -> None:
    fake = FakeSE({s: [] for s in SITES}, fail={s: 400 for s in SITES})
    result, error = await drained(fake)
    assert isinstance(error, SourceError) and "every partition failed" in str(error)
    assert [bool(p.warnings) for p in result] == [True, True, True]


async def test_budget_exhausted_is_never_a_warning() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["site"] == "beta":
            return httpx.Response(429, headers={"Retry-After": "600"})
        return httpx.Response(
            200, json={"items": [question("alpha", 1, NOW_S - 5)], "has_more": False}
        )

    result, error = await drained(handler)
    assert isinstance(error, BudgetExhaustedError) and error.retry_in_s == 600
    assert len(result) == 1 and result[0].warnings == ()  # alpha was read; no warning for beta
    assert result[0].resume == {"site": "beta"}


async def test_se_budget_error_is_not_turned_into_a_warning(small_pages: None) -> None:
    async def no_sleep(_: float) -> None:
        return None

    fake = FakeSE({"alpha": listing("alpha", 40)})
    fetcher = Fetcher(  # two requests an hour: the third is refused by the fetcher
        transport=httpx.MockTransport(fake),
        policies={HOST: HostPolicy(0.0, 2)},
        retries=0,
        sleep=no_sleep,
        clock=lambda: 0.0,
    )
    got: list[Page] = []
    with pytest.raises(BudgetExhaustedError):
        async for page in StackExchangeConnector().pages(
            config={"sites": ["alpha"]},
            cursor=None,
            resume=None,
            fetcher=fetcher,
            now=NOW,
            settings=Settings(data_dir=Path(".")),
        ):
            got.append(page)
    await fetcher.aclose()
    assert len(fake.requests) == 2 and [len(p.records) for p in got] == [5, 5]
    assert all(p.warnings == () for p in got)


# --- backoff and quota ----------------------------------------------------------------------


async def test_se_backoff_page_is_yielded_before_the_deferral() -> None:
    body = fixture("se_backoff.json")

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=body)

    result, error = await drained(handler, config={"sites": ["electronics"]})
    assert isinstance(error, BudgetExhaustedError) and error.retry_in_s == 10
    (page,) = result  # the page in hand came first
    assert ids_of(page) == ["electronics:774317", "electronics:774319"]
    assert page.resume is not None and page.resume["site"] == "electronics"
    assert entries(page) == {"electronics": 1796007463}  # the second question, 2026-11-30


async def test_se_low_quota_defers_until_midnight_after_yielding() -> None:
    fake = FakeSE({"alpha": listing("alpha", 3), "beta": listing("beta", 3)}, quota=5)
    result, error = await drained(fake, config={"sites": ["alpha", "beta"]})
    assert isinstance(error, BudgetExhaustedError)
    assert error.retry_in_s == 12 * 3600  # NOW is 12:00 UTC
    assert len(fake.requests) == 1  # beta is not asked today
    (page,) = result
    assert ids_of(page) == ["alpha:1", "alpha:2", "alpha:3"] and page.resume == {"site": "beta"}


async def test_a_quota_of_six_is_not_low() -> None:
    fake = FakeSE({"alpha": listing("alpha", 3)}, quota=6)
    await pages(fake, config={"sites": ["alpha"]})


async def test_a_backoff_longer_than_the_wait_for_midnight_wins() -> None:
    fake = FakeSE(
        {"alpha": listing("alpha", 3)}, extra={1: {"backoff": 50000, "quota_remaining": 2}}
    )
    _, error = await drained(fake, config={"sites": ["alpha"]})
    assert isinstance(error, BudgetExhaustedError) and error.retry_in_s == 50000


async def test_the_deferral_names_no_key() -> None:
    fake = FakeSE({"alpha": listing("alpha", 3)}, quota=0)
    _, error = await drained(
        fake,
        config={"sites": ["alpha"]},
        settings=Settings(data_dir=Path("."), stackexchange_key=KEY),
    )
    assert isinstance(error, BudgetExhaustedError) and KEY not in str(error) + error.url


# --- the key ---------------------------------------------------------------------------------


async def test_the_key_is_sent_only_when_set_and_only_to_the_api_host() -> None:
    fake = FakeSE({"alpha": listing("alpha", 2)})
    await pages(fake, config={"sites": ["alpha"]})
    assert "key" not in fake.requests[0].url.params
    fake = FakeSE({"alpha": listing("alpha", 2)})
    await pages(
        fake,
        config={"sites": ["alpha"]},
        settings=Settings(data_dir=Path("."), stackexchange_key=KEY),
    )
    (request,) = fake.requests
    assert request.url.host == HOST and request.url.params["key"] == KEY
    assert KEY not in request.headers.get("authorization", "")


async def test_the_key_appears_in_no_warning_and_no_validator() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["key"] == KEY
        if request.url.params["site"] == "alpha":
            raise httpx.ConnectError(f"cannot reach {request.url}")
        return httpx.Response(200, json={"items": [], "has_more": False}, headers={"etag": '"v1"'})

    result = await pages(handler, settings=Settings(data_dir=Path("."), stackexchange_key=KEY))
    for page in result:
        assert KEY not in repr(page)
    assert "key=***" in result[0].warnings[0]
    url, etag, _ = result[1].validators[0]
    assert "key=***" in url and KEY not in url
    assert etag == '"v1"'


# --- end to end through run_source -----------------------------------------------------------


def add_source(db: Database, sites: list[str]) -> None:
    with db.write() as s:
        s.add(
            Source(
                key="stackexchange",
                name="Stack Exchange",
                role="problem",
                connector="stackexchange",
                config={"sites": sites},
                state="active",
                interval_s=6 * 3600,
                created_at=NOW,
                hosts=["api.stackexchange.com"],
            )
        )


def stored(db: Database, model: Any) -> list[Any]:
    with db.read() as s:
        rows_ = list(s.scalars(select(model)))
        s.expunge_all()
        return rows_


async def test_a_run_stores_every_question_and_a_second_run_stores_nothing_again(
    db: Database, tmp_path: Path, small_pages: None
) -> None:
    add_source(db, ["alpha", "beta"])
    fake = FakeSE({"alpha": listing("alpha", 8), "beta": listing("beta", 3)})
    fetcher = make_fetcher(fake, HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(db, fetcher, settings, "stackexchange", clock=lambda: NOW)
    assert (run.outcome, run.complete, run.items_new) == ("ok", True, 11)
    source = stored(db, Source)[0]
    assert source.resume is None
    assert source.cursor == {
        "sites": {
            "alpha": listing("alpha", 8)[7]["creation_date"],
            "beta": listing("beta", 3)[2]["creation_date"],
        }
    }
    again = await intake.run_source(db, fetcher, settings, "stackexchange", clock=lambda: NOW)
    assert (again.outcome, again.items_new) == ("ok", 0)  # the last question of each, seen again
    assert len(stored(db, Item)) == 11
    await fetcher.aclose()


async def test_evidence_and_observations_reach_the_store(db: Database, tmp_path: Path) -> None:
    add_source(db, ["alpha"])
    rows = [
        question("alpha", 1, NOW_S - 100, title="It hangs &amp; reboots", score=4, view_count=90)
    ]
    fake = FakeSE({"alpha": rows})
    fetcher = make_fetcher(fake, HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(db, fetcher, settings, "stackexchange", clock=lambda: NOW)
    assert (run.outcome, run.items_new) == ("ok", 1)
    (evidence,) = stored(db, DemandEvidence)
    assert evidence.quote == "It hangs & reboots\n\nBody of question 1"
    assert evidence.author_key == "se:alpha:1001"
    assert evidence.url == "https://alpha.stackexchange.com/questions/1/why-1"
    assert evidence.domain == "alpha.stackexchange.com"
    seen = {(o.kind, o.value_num) for o in stored(db, Observation)}
    assert {("score", 4.0), ("views", 90.0), ("answers", 1.0)} <= seen
    await fetcher.aclose()


async def test_a_backoff_stores_the_page_then_defers_and_the_next_run_goes_on(
    db: Database, tmp_path: Path, small_pages: None
) -> None:
    add_source(db, ["alpha"])
    fake = FakeSE({"alpha": listing("alpha", 12)}, extra={1: {"backoff": 10}})
    fetcher = make_fetcher(fake, HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(RetryLater) as deferred:
        await intake.run_source(db, fetcher, settings, "stackexchange", clock=lambda: NOW)
    assert deferred.value.delay_s == 10
    assert len(stored(db, Item)) == 5  # the page that carried the backoff was stored
    row = stored(db, Source)[0]
    assert row.resume is not None and row.resume["site"] == "alpha"
    assert stored(db, SourceRun)[0].outcome == "partial"
    run = await intake.run_source(db, fetcher, settings, "stackexchange", clock=lambda: NOW)
    assert run.outcome == "ok" and len(stored(db, Item)) == 12
    await fetcher.aclose()


async def test_a_question_that_cannot_be_read_is_kept_whole_and_shown(
    db: Database, tmp_path: Path
) -> None:
    add_source(db, ["alpha"])
    bad = question("alpha", 2, NOW_S - 50)
    del bad["title"]
    fake = FakeSE({"alpha": [question("alpha", 1, NOW_S - 90), bad]})
    fetcher = make_fetcher(fake, HOST)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(db, fetcher, settings, "stackexchange", clock=lambda: NOW)
    assert (run.outcome, run.rejected, run.items_new) == ("partial", 1, 1)
    (kept,) = stored(db, RejectedRecord)
    assert "title" in kept.reason
    # The bad question was read: the cursor passed it, and it is shown, not lost.
    assert stored(db, Source)[0].cursor == {"sites": {"alpha": NOW_S - 50}}
    await fetcher.aclose()
