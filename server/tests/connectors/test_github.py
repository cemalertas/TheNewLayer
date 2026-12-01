"""The GitHub connectors: releases and issues, one repository at a time, without losing a row."""

from __future__ import annotations

import json
import re
import time
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlencode

import httpx
import pytest
from sqlalchemy import select

from tests.conftest import NOW
from tnl import intake
from tnl.config import Settings
from tnl.connectors import CONNECTORS, github
from tnl.connectors.base import SourceError
from tnl.connectors.github import (
    GithubIssuesConnector,
    GithubReleasesConnector,
    parse_issues,
    parse_releases,
    repos_of,
)
from tnl.db import Database
from tnl.db.models import (
    DemandEvidence,
    HttpCache,
    Item,
    ItemSource,
    Observation,
    RejectedRecord,
    Source,
    SourceRun,
)
from tnl.fetch.client import BudgetExhaustedError, Fetcher, HostPolicy
from tnl.ids import ids_from_text
from tnl.ingest import Page
from tnl.registry import load_registry
from tnl.worker import RetryLater

FIXTURES = Path(__file__).parent / "fixtures"
A, B, C = "acme/alpha", "acme/beta", "acme/gamma"
REPOS = [A, B, C]


def fixture(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def stamp(moment: datetime) -> str:
    return moment.strftime("%Y-%m-%dT%H:%M:%SZ")


def ago(**kwargs: float) -> datetime:
    return NOW - timedelta(**kwargs)


# --- rows ------------------------------------------------------------------------------------


def release_row(repo: str, n: int, when: datetime, *, draft: bool = False) -> dict[str, Any]:
    return {
        "url": f"https://api.github.com/repos/{repo}/releases/{n}",
        "html_url": f"https://github.com/{repo}/releases/tag/v{n}",
        "id": n,
        "tag_name": f"v{n}",
        "name": f"Release {n}",
        "draft": draft,
        "prerelease": False,
        "created_at": stamp(when),
        "published_at": None if draft else stamp(when),
        "body": f"Notes of release {n}",
        "author": {"login": "release-bot"},
    }


def issue_row(
    repo: str,
    n: int,
    when: datetime,
    *,
    pr: bool = False,
    comments: int = 0,
    plus: int = 0,
    body: str | None = None,
) -> dict[str, Any]:
    row: dict[str, Any] = {
        "url": f"https://api.github.com/repos/{repo}/issues/{n}",
        "html_url": f"https://github.com/{repo}/{'pull' if pr else 'issues'}/{n}",
        "number": n,
        "title": f"Issue {n}",
        "body": f"Body of issue {n}" if body is None else body,
        "state": "open",
        "created_at": stamp(when),
        "updated_at": stamp(when),
        "comments": comments,
        "reactions": {"total_count": plus, "+1": plus},
        "user": {"login": f"user{n}"},
    }
    if pr:
        row["pull_request"] = {"url": f"https://api.github.com/repos/{repo}/pulls/{n}"}
    return row


@dataclass(frozen=True)
class Flavor:
    name: str
    endpoint: str
    row: Callable[..., dict[str, Any]]
    connector: Any
    ext: Callable[[str, int], str]  # the external id of row n of a repository


RELEASES = Flavor(
    "github_releases", "releases", release_row, GithubReleasesConnector, lambda r, n: f"{r}@v{n}"
)
ISSUES = Flavor(
    "github_issues", "issues", issue_row, GithubIssuesConnector, lambda r, n: f"{r}#{n}"
)
BOTH = pytest.mark.parametrize("flavor", [RELEASES, ISSUES], ids=["releases", "issues"])


def rows(
    flavor: Flavor,
    repo: str,
    count: int,
    *,
    top: int | None = None,
    newest: timedelta = timedelta(hours=1),
    step: timedelta = timedelta(minutes=30),
) -> list[dict[str, Any]]:
    """``count`` rows, newest first, numbered ``top`` downwards, ``step`` apart."""
    top = count if top is None else top
    return [flavor.row(repo, top - k, NOW - newest - step * k) for k in range(count)]


# --- the API as a mock transport -------------------------------------------------------------


class FakeGitHub:
    """``/repos/{repo}/{endpoint}`` per repository, newest first, paged with ``Link`` headers
    that name the repository by number, as the real API does. ``since`` is not applied: the
    real API returns issues created before it that were updated after it, so a connector has
    to cope with older rows on every page."""

    def __init__(
        self,
        flavor: Flavor,
        listings: dict[str, list[dict[str, Any]]],
        *,
        fail: dict[tuple[str, int | None], int] | None = None,
        limited_from: int | None = None,
        zero_on: int | None = None,
    ) -> None:
        self.flavor = flavor
        self.listings = listings
        self.ids = {repo: 1000 + n for n, repo in enumerate(listings)}
        self.etags = {repo: f'W/"{repo}-1"' for repo in listings}
        self.fail = fail or {}
        self.limited_from = limited_from  # from this request on: 429, Retry-After 600
        self.zero_on = zero_on  # this request's answer says x-ratelimit-remaining: 0
        self.requests: list[httpx.Request] = []
        self.seen: list[tuple[str, int, bool]] = []  # (repo, page, sent If-None-Match)

    def repo_of(self, path: str) -> str:
        found = re.match(r"^/repos/([^/]+/[^/]+)/\w+$", path)
        if found:
            return found.group(1)
        by_id = re.match(r"^/repositories/(\d+)/\w+$", path)
        assert by_id, path
        return next(repo for repo, n in self.ids.items() if n == int(by_id.group(1)))

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        repo = self.repo_of(request.url.path)
        params = dict(request.url.params)
        first = "page" not in params
        page = int(params.pop("page", "1"))
        size = int(params["per_page"])
        sent = "if-none-match" in request.headers
        self.seen.append((repo, page, sent))
        if self.limited_from is not None and len(self.requests) >= self.limited_from:
            return httpx.Response(429, headers={"Retry-After": "600"})
        status = self.fail.get((repo, page)) or self.fail.get((repo, None))
        if status:
            return httpx.Response(status, json={"message": "Not Found"})
        headers: dict[str, str] = {}
        if first:
            headers["ETag"] = self.etags[repo]
            if request.headers.get("if-none-match") == self.etags[repo]:
                return httpx.Response(304, headers=headers)
        listing = self.listings[repo]
        if page * size < len(listing):
            more = urlencode({**params, "page": page + 1})
            link = f"https://api.github.com/repositories/{self.ids[repo]}/{self.flavor.endpoint}"
            headers["Link"] = f'<{link}?{more}>; rel="next", <{link}?page=99>; rel="last"'
        if self.zero_on == len(self.requests):
            headers["x-ratelimit-remaining"] = "0"
            headers["x-ratelimit-reset"] = str(int(time.time()) + 3600)
        return httpx.Response(200, json=listing[(page - 1) * size : page * size], headers=headers)


@pytest.fixture
def small_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(github, "PER_PAGE", 5)


DEFAULT_DB: list[Database] = []


@pytest.fixture(autouse=True)
def _default_db(db: Database) -> Iterator[None]:
    """The first request of a release listing is conditional, so every fetcher gets the
    test's database to read validators from."""
    DEFAULT_DB[:] = [db]
    yield
    DEFAULT_DB.clear()


def make_fetcher(
    handler: Callable[[httpx.Request], httpx.Response], db: Database | None = None
) -> Fetcher:
    async def no_sleep(_: float) -> None:
        return None

    return Fetcher(
        db=db or DEFAULT_DB[0],
        transport=httpx.MockTransport(handler),
        policies={"api.github.com": HostPolicy(0.0)},
        retries=0,
        sleep=no_sleep,
    )


async def drain(
    flavor: Flavor,
    fetcher: Fetcher,
    *,
    repos: list[str] | None = None,
    cursor: dict[str, Any] | None = None,
    resume: dict[str, Any] | None = None,
    extra: dict[str, Any] | None = None,
) -> tuple[list[Page], BaseException | None]:
    """Every page the connector yields, and the exception that ended it (or None)."""
    config = {"repos": REPOS if repos is None else repos, **(extra or {})}
    pages: list[Page] = []
    try:
        async for page in flavor.connector().pages(
            config=config,
            cursor=cursor,
            resume=resume,
            fetcher=fetcher,
            now=NOW,
            settings=Settings(data_dir=Path(".")),
        ):
            pages.append(page)
    except Exception as exc:
        return pages, exc
    finally:
        await fetcher.aclose()
    return pages, None


async def pages_of(flavor: Flavor, fake: FakeGitHub, db: Database | None = None, **kw: Any) -> Any:
    pages, error = await drain(flavor, make_fetcher(fake, db), **kw)
    assert error is None, error
    return pages


def entry(repo: str, moment: datetime) -> dict[str, Any]:
    return {"repos": {repo: moment.isoformat()}}


def put_cache(db: Database, url: str, etag: str) -> None:
    with db.write() as s:
        s.add(HttpCache(url=url, etag=etag, last_modified=None, updated_at=NOW))


def first_url(repo: str, endpoint: str = "releases") -> str:
    return f"https://api.github.com/repos/{repo}/{endpoint}?per_page={github.PER_PAGE}"


# --- parsing: releases -----------------------------------------------------------------------


def test_parse_releases_fixture() -> None:
    records, rejected = parse_releases(fixture("github_releases.json"))
    assert rejected == []
    assert [r.external_id for r in records] == [
        "espressif/esp-idf@v5.4.5",
        "espressif/esp-idf@v6.1.1",
        "espressif/esp-idf@v5.5.6",
    ]
    first = records[0]
    assert first.kind == "release"
    assert first.url == "https://github.com/espressif/esp-idf/releases/tag/v5.4.5"
    assert first.title == "ESP-IDF Release v5.4.5"
    assert first.body.startswith("Documentation for IDF v5.4.5")
    assert first.published_at == datetime(2026, 11, 27, 1, 49, 4, tzinfo=UTC)
    assert first.ids == (("gh_release", "espressif/esp-idf@v5.4.5"),)
    mentions = tuple(
        ("mentions", scheme, value)
        for scheme, value in ids_from_text(f"{first.title}\n{first.body}")
    )
    assert first.links == (("release_of", "github", "espressif/esp-idf"), *mentions)
    assert first.observations == ()
    assert first.raw is not None and first.raw["id"] == 459056058


def test_a_prerelease_has_an_observation_and_a_missing_name_falls_back_to_the_tag() -> None:
    row = release_row("a/b", 3, ago(days=1))
    row.update(prerelease=True, name=None)
    ((record,), _) = parse_releases(json.dumps([row]))
    assert record.title == "v3"
    assert [(o.kind, o.value) for o in record.observations] == [("prerelease", True)]
    row["name"] = ""
    assert parse_releases(json.dumps([row]))[0][0].title == "v3"


def test_drafts_are_skipped() -> None:
    rows_ = [release_row("a/b", 1, ago(days=2)), release_row("a/b", 2, ago(days=1), draft=True)]
    records, rejected = parse_releases(json.dumps(rows_))
    assert [r.external_id for r in records] == ["a/b@v1"] and rejected == []


# --- parsing: issues -------------------------------------------------------------------------


def test_parse_issues_fixture() -> None:
    records, rejected = parse_issues(fixture("github_issues.json"))
    assert rejected == []
    assert [r.external_id for r in records] == [
        "zephyrproject-rtos/zephyr#127591",
        "zephyrproject-rtos/zephyr#127553",
    ]
    first = records[0]
    assert first.kind == "issue"
    assert first.url == "https://github.com/zephyrproject-rtos/zephyr/issues/127591"
    assert first.title == "drivers: i2c: renesas: Make i2c recover more robust"
    assert first.body.startswith("### Describe the bug\n\nThe I2C recover mechanism")
    assert first.published_at == datetime(2026, 11, 30, 8, 7, 1, tzinfo=UTC)
    assert first.ids == (("gh_issue", "zephyrproject-rtos/zephyr#127591"),)
    assert first.links[0] == ("about", "github", "zephyrproject-rtos/zephyr")
    assert [(o.kind, o.value_num, o.only_on_change) for o in first.observations] == [
        ("comments", 1.0, True),
        ("reactions_plus_one", 0.0, True),
    ]
    assert first.raw is not None and first.raw["number"] == 127591


def test_pull_requests_are_not_issues() -> None:
    rows_ = [issue_row("a/b", 1, ago(days=2), pr=True), issue_row("a/b", 2, ago(days=3))]
    records, rejected = parse_issues(json.dumps(rows_))
    assert [r.external_id for r in records] == ["a/b#2"] and rejected == []
    with pytest.raises(ValueError, match="pull request"):
        github.issue_record(rows_[0])


def test_issue_evidence_quote_is_verbatim_and_has_an_author_key() -> None:
    records, _ = parse_issues(fixture("github_issues.json"))
    raw_body = records[0].raw["body"]  # type: ignore[index]
    evidence = records[0].evidence
    assert evidence is not None
    assert evidence.quote == records[0].title + "\n\n" + raw_body[:1000]
    assert evidence.quote in records[0].title + "\n\n" + raw_body
    assert evidence.author_key == "github:XavierChapron"
    assert evidence.kind == "statement"


def test_a_long_body_is_cut_for_the_record_and_shorter_for_the_quote() -> None:
    long_body = "x" * 25_000
    ((record,), _) = parse_issues(json.dumps([issue_row("a/b", 1, ago(days=1), body=long_body)]))
    assert len(record.body) == 20_000
    assert record.evidence is not None and record.evidence.quote == "Issue 1\n\n" + "x" * 1000
    assert record.raw is not None and len(record.raw["body"]) == 25_000  # the source record whole
    ((empty,), _) = parse_issues(json.dumps([issue_row("a/b", 2, ago(days=1), body="")]))
    assert empty.evidence is not None and empty.evidence.quote == "Issue 2"
    row = issue_row("a/b", 3, ago(days=1))
    row.update(body=None, user=None)
    ((ghost,), _) = parse_issues(json.dumps([row]))
    assert ghost.body == "" and ghost.evidence is not None and ghost.evidence.author_key is None


def test_links_mention_every_id_found_in_title_and_body() -> None:
    row = issue_row(
        "a/b", 1, ago(days=1), body="See github.com/acme/widget and arXiv:2501.01234v2, 10.1000/x.5"
    )
    ((record,), _) = parse_issues(json.dumps([row]))
    wanted = ids_from_text(f"{record.title}\n{row['body']}")
    assert len(wanted) == 3
    assert record.links == (
        ("about", "github", "a/b"),
        *(("mentions", scheme, value) for scheme, value in wanted),
    )


@BOTH
def test_missing_envelope_raises_source_error(flavor: Flavor) -> None:
    parse = parse_issues if flavor is ISSUES else parse_releases
    for payload in (
        b'{"message": "Not Found", "documentation_url": "https://docs.github.com"}',
        b'{"message": "API rate limit exceeded for 1.2.3.4."}',
        b"<html>Unicorn!</html>",
        b"",
        b"[{",
        b'"[]"',
        b"null",
    ):
        with pytest.raises(SourceError):
            parse(payload)
    assert parse(b"[]") == ([], [])  # an empty list is an answer


@BOTH
def test_bad_row_is_rejected_and_the_rest_are_kept(flavor: Flavor) -> None:
    good = flavor.row("a/b", 1, ago(days=1))
    no_time = flavor.row("a/b", 2, ago(days=1))
    no_time["published_at" if flavor is RELEASES else "created_at"] = "soon"
    no_id = flavor.row("a/b", 3, ago(days=1))
    del no_id["tag_name" if flavor is RELEASES else "number"]
    odd = "not an object"
    parse = parse_issues if flavor is ISSUES else parse_releases
    records, rejected = parse(json.dumps([good, no_time, no_id, odd]))
    assert [r.external_id for r in records] == ["a/b@v1" if flavor is RELEASES else "a/b#1"]
    assert len(rejected) == 3
    assert rejected[0].raw == no_time and rejected[1].raw == no_id  # the whole row
    assert rejected[2].raw == {"row": odd}


# --- config ----------------------------------------------------------------------------------


def test_the_repos_of_the_config_are_checked() -> None:
    assert repos_of({"repos": ["a/b", "ARM-software/CMSIS-NN"]}) == ["a/b", "ARM-software/CMSIS-NN"]
    for config in (
        {},
        {"repos": []},
        {"repos": "a/b"},
        {"repos": ["ab"]},
        {"repos": ["a/b/c"]},
        {"repos": ["a/b", "A/B"]},
        {"repos": ["a/b?x=1"]},
        {"repos": [3]},
    ):
        with pytest.raises(SourceError, match="config error"):
            repos_of(config)


@BOTH
async def test_a_config_error_ends_the_run_before_any_request(flavor: Flavor) -> None:
    fake = FakeGitHub(flavor, {})
    pages, error = await drain(flavor, make_fetcher(fake), repos=[])
    assert isinstance(error, SourceError) and pages == [] and fake.requests == []
    pages, error = await drain(flavor, make_fetcher(fake), extra={"first_lookback_days": 0})
    assert isinstance(error, SourceError) and "first_lookback_days" in str(error)


def test_the_registry_rows_are_valid_and_registered() -> None:
    entries = {e.key: e for e in load_registry()}
    for key, flavor, want in (
        ("github_releases", RELEASES, 15),
        ("github_issues", ISSUES, 12),
    ):
        row = entries[key]
        names = repos_of(row.config)
        assert len(names) == want
        assert row.interval_s == 6 * 3600
        assert isinstance(CONNECTORS[key], flavor.connector)
        assert {"espressif/esp-idf", "zephyrproject-rtos/zephyr"} <= set(names)
    assert entries["github_releases"].role == "technology"
    assert entries["github_issues"].role == "problem"
    assert "api.github.com" in entries["github_issues"].hosts


# --- the first request -----------------------------------------------------------------------


async def test_the_releases_request_and_its_first_lookback() -> None:
    fake = FakeGitHub(RELEASES, {A: rows(RELEASES, A, 2)})
    await pages_of(RELEASES, fake, repos=[A])
    (request,) = fake.requests
    assert str(request.url) == "https://api.github.com/repos/acme/alpha/releases?per_page=100"
    assert request.headers["user-agent"] == "tnl/0.1"


@BOTH
async def test_first_run_looks_back_seven_days_and_the_config_can_change_it(
    flavor: Flavor,
) -> None:
    listing = [
        flavor.row(A, 3, ago(days=1)),
        flavor.row(A, 2, ago(days=6)),
        flavor.row(A, 1, ago(days=8)),
    ]
    pages = await pages_of(flavor, FakeGitHub(flavor, {A: listing}), repos=[A])
    assert [r.external_id for r in pages[0].records] == [flavor.ext(A, 3), flavor.ext(A, 2)]
    pages = await pages_of(
        flavor,
        FakeGitHub(flavor, {A: listing}),
        repos=[A],
        extra={"first_lookback_days": 2},
    )
    assert len(pages[0].records) == 1
    # Nothing in the window: the entry is the window's start, not an invented time.
    pages = await pages_of(
        flavor,
        FakeGitHub(flavor, {A: [flavor.row(A, 1, ago(days=30))]}),
        repos=[A],
    )
    assert not pages[0].records
    assert pages[0].cursor == {"repos": {A: ago(days=7).isoformat()}}


async def test_issues_send_since_from_the_repo_cursor() -> None:
    cursor = {"repos": {A: "2026-11-30T10:00:00+00:00", "other/repo": "2026-11-01T00:00:00+00:00"}}
    fake = FakeGitHub(ISSUES, {A: rows(ISSUES, A, 2), B: rows(ISSUES, B, 1)})
    await pages_of(ISSUES, fake, repos=[A, B], cursor=cursor)
    first, second = fake.requests
    assert first.url.path == "/repos/acme/alpha/issues"
    assert dict(first.url.params) == {
        "state": "all",
        "sort": "created",
        "direction": "desc",
        "since": "2026-11-30T10:00:00Z",
        "per_page": "100",
    }
    assert second.url.params["since"] == "2026-11-24T12:00:00Z"  # B has no entry: now - 7 days


async def test_issue_requests_are_never_conditional() -> None:
    fake = FakeGitHub(ISSUES, {A: rows(ISSUES, A, 2)})
    pages = await pages_of(ISSUES, fake, repos=[A])
    assert fake.seen == [(A, 1, False)] and all(p.validators == () for p in pages)


# --- boundaries and paging -------------------------------------------------------------------


@BOTH
async def test_entry_at_exactly_the_cursor_time_is_yielded(flavor: Flavor) -> None:
    edge = datetime(2026, 11, 30, 10, 0, tzinfo=UTC)
    listing = [
        flavor.row(A, 3, edge + timedelta(seconds=1)),
        flavor.row(A, 2, edge),
        flavor.row(A, 1, edge - timedelta(seconds=1)),
    ]
    pages = await pages_of(
        flavor, FakeGitHub(flavor, {A: listing}), repos=[A], cursor=entry(A, edge)
    )
    assert [r.external_id for r in pages[0].records] == [flavor.ext(A, 3), flavor.ext(A, 2)]
    assert pages[0].cursor == {"repos": {A: (edge + timedelta(seconds=1)).isoformat()}}


@BOTH
async def test_next_link_is_followed_until_the_end_of_the_list(flavor: Flavor) -> None:
    listing = rows(flavor, A, 250)  # 250 new entries, nothing older
    fake = FakeGitHub(flavor, {A: listing})
    pages = await pages_of(flavor, fake, repos=[A])
    assert [(p, c) for _, p, c in fake.seen] == [(1, False), (2, False), (3, False)]
    assert [len(p.records) for p in pages] == [100, 100, 50]
    assert [p.resume is None for p in pages] == [False, False, True]
    assert pages[0].resume is not None and pages[0].resume["next"].endswith("page=2")
    assert pages[0].cursor is None and pages[1].cursor is None
    assert pages[2].cursor == {"repos": {A: ago(hours=1).isoformat()}}
    assert len(fake.requests) == 3
    # The next requests are the links, and only the first one is built by the connector.
    assert fake.requests[1].url.path == f"/repositories/{fake.ids[A]}/{flavor.endpoint}"


async def test_releases_end_on_a_page_that_is_wholly_older_issues_on_the_first_older_row(
    small_pages: None,
) -> None:
    new, old = 7, 8
    for flavor, requests in ((RELEASES, 3), (ISSUES, 2)):
        listing = rows(flavor, A, new, top=108) + rows(flavor, A, old, newest=timedelta(days=8))
        fake = FakeGitHub(flavor, {A: listing})
        pages = await pages_of(flavor, fake, repos=[A])
        # releases: page 1 is new, page 2 holds 2 new and 3 old (not wholly older), page 3 is
        # wholly older. issues: page 2 holds the first older row, and the listing is ordered
        # by the time that is compared.
        assert len(fake.requests) == requests, flavor.name
        assert sum(len(p.records) for p in pages) == new
        assert pages[-1].cursor is not None and pages[-1].resume is None


async def test_a_release_page_of_drafts_does_not_end_the_repository(small_pages: None) -> None:
    listing = [release_row(A, n, ago(hours=n), draft=True) for n in range(5)]
    listing += rows(RELEASES, A, 3, top=100)
    fake = FakeGitHub(RELEASES, {A: listing})
    pages = await pages_of(RELEASES, fake, repos=[A])
    assert len(fake.requests) == 2 and len(pages[1].records) == 3
    assert not pages[0].records and pages[0].cursor is None


async def test_an_empty_page_that_promises_more_does_not_end_the_repository() -> None:
    answers = [
        httpx.Response(
            200,
            json=[],
            headers={"Link": '<https://api.github.com/repositories/7/releases?page=2>; rel="next"'},
        ),
        httpx.Response(200, json=[release_row(A, 1, ago(hours=2))]),
    ]
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return answers[len(seen) - 1]

    pages, error = await drain(RELEASES, make_fetcher(handler), repos=[A])
    assert error is None and len(seen) == 2
    assert not pages[0].records and pages[0].resume is not None and pages[0].cursor is None
    assert len(pages[1].records) == 1 and pages[1].cursor is not None


@BOTH
async def test_the_cursor_never_moves_back_and_never_passes_now(flavor: Flavor) -> None:
    newer = ago(hours=1)
    pages = await pages_of(
        flavor,
        FakeGitHub(flavor, {A: [flavor.row(A, 1, ago(hours=30))]}),
        repos=[A],
        cursor=entry(A, newer),
    )
    assert pages[0].cursor == {"repos": {A: newer.isoformat()}}  # nothing newer was read
    future = [flavor.row(A, 2, NOW + timedelta(days=3)), flavor.row(A, 1, ago(hours=1))]
    pages = await pages_of(flavor, FakeGitHub(flavor, {A: future}), repos=[A])
    assert pages[0].cursor == {"repos": {A: NOW.isoformat()}}
    # An entry that is ahead of the clock (it was written when the clock was wrong) stays.
    ahead = NOW + timedelta(days=2)
    pages = await pages_of(
        flavor, FakeGitHub(flavor, {A: future}), repos=[A], cursor=entry(A, ahead)
    )
    assert pages[0].cursor == {"repos": {A: ahead.isoformat()}}


@BOTH
async def test_page_cursor_keeps_the_other_repositories(flavor: Flavor) -> None:
    kept = {B: "2026-11-30T00:00:00+00:00", "gone/repo": "2026-10-01T00:00:00+00:00"}
    listings = {repo: rows(flavor, repo, 2) for repo in (A, B, C)}
    pages = await pages_of(flavor, FakeGitHub(flavor, listings), cursor={"repos": kept})
    whole = [p.cursor for p in pages if p.cursor is not None]
    assert len(whole) == 3
    newest = ago(hours=1).isoformat()
    assert whole[0] == {"repos": {**kept, A: newest}}
    assert whole[1]["repos"][A] == newest and whole[1]["repos"]["gone/repo"] == kept["gone/repo"]
    assert whole[2]["repos"] == {**kept, A: newest, B: newest, C: newest}


@BOTH
async def test_the_last_page_of_each_repository_names_the_next_one(flavor: Flavor) -> None:
    listings = {repo: rows(flavor, repo, 2) for repo in REPOS}
    pages = await pages_of(flavor, FakeGitHub(flavor, listings))
    resumes = [p.resume for p in pages]
    assert [r and r["repo"] for r in resumes] == [B, C, None]
    assert all(r is None or r["next"] is None for r in resumes)


async def test_a_run_does_not_trust_a_next_link_that_leaves_github(small_pages: None) -> None:
    for link in (
        "https://evil.example/repos/acme/alpha/releases?page=2",
        "http://api.github.com/repos/acme/alpha/releases?page=2",
        "https://api.github.com/repos/other/repo/releases?page=2",
        "https://api.github.com/repos/acme/alpha/issues?page=2",
        "https://api.github.com:8443/repos/acme/alpha/releases?page=2",
        "https://user@api.github.com/repos/acme/alpha/releases?page=2",
    ):
        seen: list[httpx.Request] = []

        def handler(
            request: httpx.Request, link: str = link, seen: list[httpx.Request] = seen
        ) -> httpx.Response:
            seen.append(request)
            return httpx.Response(
                200,
                json=[release_row(A, 1, ago(hours=1))],
                headers={"Link": f'<{link}>; rel="next"'},
            )

        pages, error = await drain(RELEASES, make_fetcher(handler), repos=[A])
        assert isinstance(error, SourceError), link  # the only repository failed
        assert len(seen) == 1, link
        assert "next link" in pages[0].warnings[0] and pages[0].records == ()


async def test_a_next_link_that_repeats_is_a_failure_not_a_loop(small_pages: None) -> None:
    link = "https://api.github.com/repositories/9/releases?per_page=5&page=2"

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json=[release_row(A, n, ago(hours=n)) for n in range(1, 6)],
            headers={"Link": f'<{link}>; rel="next"'},
        )

    pages, error = await drain(RELEASES, make_fetcher(handler), repos=[A])
    assert isinstance(error, SourceError)
    assert [bool(p.records) for p in pages] == [True, False]
    assert "repeats" in pages[-1].warnings[0]


# --- resume ----------------------------------------------------------------------------------


@BOTH
async def test_resume_continues_where_the_last_page_stopped(
    flavor: Flavor, small_pages: None
) -> None:
    listings = {repo: rows(flavor, repo, 12) for repo in (A, B)}
    fake = FakeGitHub(flavor, listings)
    pages = await pages_of(flavor, fake, repos=[A, B])
    assert [len(p.records) for p in pages] == [5, 5, 2, 5, 5, 2]
    resume = pages[1].resume  # after page 2 of A
    assert resume is not None and resume["repo"] == A and resume["next"].endswith("page=3")
    for key in ("newest", "since", "pages", "validators"):
        assert key in resume
    again = FakeGitHub(flavor, listings)
    rest = await pages_of(flavor, again, repos=[A, B], resume=json.loads(json.dumps(resume)))
    assert [(r, p) for r, p, _ in again.seen] == [(A, 3), (B, 1), (B, 2), (B, 3)]
    assert [p.records for p in rest] == [p.records for p in pages[2:]]
    # The cursor entry of A is what a run that was never cut would have written.
    assert rest[0].cursor == pages[2].cursor


@BOTH
async def test_a_resume_naming_a_repository_the_config_no_longer_has_is_ignored(
    flavor: Flavor,
) -> None:
    fake = FakeGitHub(flavor, {A: rows(flavor, A, 2), B: rows(flavor, B, 2)})
    gone = {
        "repo": "gone/repo",
        "next": f"https://api.github.com/repositories/1000/{flavor.endpoint}?per_page=100&page=3",
        "newest": None,
        "since": ago(days=1).isoformat(),
        "pages": 1,
        "validators": None,
    }
    await pages_of(flavor, fake, repos=[A, B], resume=gone)
    assert [(r, p) for r, p, _ in fake.seen] == [(A, 1), (B, 1)]  # from the start, not from page 3


@BOTH
async def test_a_resume_that_does_not_fit_is_ignored(flavor: Flavor) -> None:
    link = f"https://api.github.com/repositories/1001/{flavor.endpoint}?per_page=100&page=2"
    good = {"repo": B, "next": link, "newest": None, "since": ago(days=1).isoformat(), "pages": 1}
    for broken in (
        "text",
        {"repo": 3, "next": None},
        {**good, "next": "https://evil.example/x"},
        {**good, "next": 5},
        {**good, "since": None},
        {**good, "since": "yesterday"},
        {**good, "newest": "yesterday"},
        {**good, "pages": -1},
        {**good, "pages": True},
        {**good, "pages": 10_000},
        {**good, "validators": ["https://evil.example/x", None, None]},
        {**good, "validators": ["https://api.github.com/x", 3, None]},
        {**good, "validators": "etag"},
    ):
        fake = FakeGitHub(flavor, {A: rows(flavor, A, 1), B: rows(flavor, B, 1)})
        await pages_of(flavor, fake, repos=[A, B], resume=broken)
        assert [(r, p) for r, p, _ in fake.seen] == [(A, 1), (B, 1)], broken
    fake = FakeGitHub(flavor, {A: rows(flavor, A, 1), B: rows(flavor, B, 1)})
    await pages_of(flavor, fake, repos=[A, B], resume=good)
    assert [(r, p) for r, p, _ in fake.seen] == [(B, 2)]  # the good one is followed


async def test_a_resume_that_starts_a_repository_skips_the_ones_before_it() -> None:
    fake = FakeGitHub(RELEASES, {repo: rows(RELEASES, repo, 1) for repo in REPOS})
    await pages_of(RELEASES, fake, resume={"repo": C, "next": None})
    assert [r for r, _, _ in fake.seen] == [C]


# --- conditional requests and validators -----------------------------------------------------


async def test_first_request_is_conditional_and_304_ends_the_repository(
    db: Database, small_pages: None
) -> None:
    put_cache(db, first_url(A), 'W/"acme/alpha-1"')
    cursor = {"repos": {A: "2026-11-30T00:00:00+00:00", B: "2026-11-29T00:00:00+00:00"}}
    fake = FakeGitHub(RELEASES, {A: rows(RELEASES, A, 3), B: rows(RELEASES, B, 3)})
    pages = await pages_of(RELEASES, fake, db, repos=[A, B], cursor=cursor)
    assert fake.requests[0].headers["if-none-match"] == 'W/"acme/alpha-1"'
    assert fake.seen == [(A, 1, True), (B, 1, False)]  # B has no validators: a plain request
    first = pages[0]
    assert first.validators == ((first_url(A), 'W/"acme/alpha-1"', None),)  # the same again
    assert not first.records and first.cursor is None and first.warnings == ()
    assert first.resume is not None and first.resume["repo"] == B and first.resume["next"] is None
    assert pages[1].cursor["repos"][A] == cursor["repos"][A]  # A is as it was
    assert pages[1].records


async def test_no_conditional_request_while_a_resume_is_pending(
    db: Database, small_pages: None
) -> None:
    listings = {repo: rows(RELEASES, repo, 12) for repo in (A, B)}
    pages = await pages_of(RELEASES, FakeGitHub(RELEASES, listings), repos=[A, B])
    link = pages[0].resume  # after page 1 of A
    assert link is not None and link["repo"] == A and link["next"] is not None

    # The ETags of both first pages are known now and they match what the API holds: a
    # conditional request for A would be answered 304 and A's pages 2 and 3 would be lost.
    put_cache(db, first_url(A), 'W/"acme/alpha-1"')
    put_cache(db, first_url(B), 'W/"acme/beta-1"')
    fake = FakeGitHub(RELEASES, listings)
    await pages_of(RELEASES, fake, repos=[A, B], resume=link)
    assert fake.seen == [(A, 2, False), (A, 3, False), (B, 1, True)]  # B starts fresh: asks
    # A resume whose next is null starts that repository, and then the request is conditional.
    again = FakeGitHub(RELEASES, listings)
    await pages_of(RELEASES, again, repos=[A, B], resume={"repo": A, "next": None})
    assert again.seen[0] == (A, 1, True)


async def test_the_validators_of_the_first_answer_travel_in_the_resume_and_are_written_last(
    small_pages: None,
) -> None:
    fake = FakeGitHub(RELEASES, {A: rows(RELEASES, A, 12)})
    pages = await pages_of(RELEASES, fake, repos=[A])
    assert [p.validators for p in pages[:2]] == [(), ()]
    assert pages[0].resume is not None
    assert pages[0].resume["validators"] == [first_url(A), 'W/"acme/alpha-1"', None]
    assert (
        pages[1].resume is not None
        and pages[1].resume["validators"] == pages[0].resume["validators"]
    )
    assert pages[2].validators == ((first_url(A), 'W/"acme/alpha-1"', None),)
    assert pages[2].resume is None


async def test_etag_is_saved_only_with_the_stored_page(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_source(db, RELEASES, [A])
    fake = FakeGitHub(RELEASES, {A: rows(RELEASES, A, 3)})
    fetcher = make_fetcher(fake, db)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    real = intake.store_page
    calls: list[int] = []

    def failing(*args: Any, **kwargs: Any) -> Any:
        calls.append(1)
        if len(calls) == 1:
            raise OSError("the disk is full")
        return real(*args, **kwargs)

    monkeypatch.setattr(intake, "store_page", failing)
    with pytest.raises(OSError):
        await intake.run_source(db, fetcher, settings, "github_releases", clock=lambda: NOW)
    assert stored(db, HttpCache) == [] and stored(db, Item) == []
    # The next request has nothing to be conditional on, so it cannot be a 304.
    run = await intake.run_source(db, fetcher, settings, "github_releases", clock=lambda: NOW)
    assert fake.seen[:2] == [(A, 1, False), (A, 1, False)]
    assert (run.outcome, run.items_new) == ("ok", 3)
    (cached,) = stored(db, HttpCache)
    assert (cached.url, cached.etag) == (first_url(A), 'W/"acme/alpha-1"')
    # Now it is stored, and the run after it asks "has it changed?" and is told no.
    again = await intake.run_source(db, fetcher, settings, "github_releases", clock=lambda: NOW)
    assert fake.seen[2] == (A, 1, True) and len(fake.requests) == 3
    assert (again.outcome, again.items_new, again.pages) == ("ok", 0, 1)
    await fetcher.aclose()


async def test_a_run_cut_after_the_first_page_leaves_no_validators(
    db: Database, tmp_path: Path, small_pages: None
) -> None:
    add_source(db, RELEASES, [A])
    fake = FakeGitHub(RELEASES, {A: rows(RELEASES, A, 12)})
    fetcher = make_fetcher(fake, db)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(RetryLater):
        await intake.run_source(
            db, fetcher, settings, "github_releases", clock=lambda: NOW, max_pages=1
        )
    assert stored(db, HttpCache) == []  # the next run's first request cannot be a 304
    row = stored(db, Source)[0]
    assert row.cursor is None and row.resume["next"] is not None
    assert row.resume["validators"] == [first_url(A), 'W/"acme/alpha-1"', None]
    fake.seen.clear()
    run = await intake.run_source(db, fetcher, settings, "github_releases", clock=lambda: NOW)
    assert run.outcome == "ok" and len(stored(db, Item)) == 12
    assert fake.seen == [(A, 2, False), (A, 3, False)]
    (cached,) = stored(db, HttpCache)
    assert cached.etag == 'W/"acme/alpha-1"'
    await fetcher.aclose()


async def test_a_repository_that_fails_writes_no_validators(
    db: Database, tmp_path: Path, small_pages: None
) -> None:
    add_source(db, RELEASES, [A, B])
    fake = FakeGitHub(
        RELEASES,
        {A: rows(RELEASES, A, 12), B: rows(RELEASES, B, 2)},
        fail={(A, 2): 500},
    )
    fetcher = make_fetcher(fake, db)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(db, fetcher, settings, "github_releases", clock=lambda: NOW)
    assert run.outcome == "partial" and "acme/alpha" in (run.error or "")
    assert [c.url for c in stored(db, HttpCache)] == [first_url(B)]  # B's, not A's
    row = stored(db, Source)[0]
    assert set(row.cursor["repos"]) == {B}  # A's entry is as it was: none
    await fetcher.aclose()


# --- a repository that fails -----------------------------------------------------------------


@BOTH
async def test_missing_repo_is_a_warning_and_the_rest_continue(flavor: Flavor) -> None:
    fake = FakeGitHub(
        flavor,
        {repo: rows(flavor, repo, 2) for repo in REPOS},
        fail={(B, None): 404},
    )
    kept = "2026-11-30T00:00:00+00:00"
    pages = await pages_of(flavor, fake, cursor={"repos": {B: kept}})
    (warned,) = [p for p in pages if p.warnings]
    assert warned.warnings[0].startswith("repository acme/beta: HTTP 404")
    assert not warned.records and warned.cursor is None and warned.validators == ()
    assert warned.resume is not None and warned.resume["repo"] == C
    cursors = [p.cursor["repos"] for p in pages if p.cursor is not None]
    assert [sorted(c) for c in cursors] == [[A, B], [A, B, C]]
    assert all(c[B] == kept for c in cursors)  # B's entry is what it was
    for status in (410, 500):
        fake = FakeGitHub(
            flavor, {A: rows(flavor, A, 1), B: rows(flavor, B, 1)}, fail={(A, None): status}
        )
        pages = await pages_of(flavor, fake, repos=[A, B])
        assert f"HTTP {status}" in pages[0].warnings[0] and pages[1].records


@BOTH
async def test_a_page_that_is_not_a_list_is_a_warning_for_its_repository(flavor: Flavor) -> None:
    fake = FakeGitHub(flavor, {B: rows(flavor, B, 2)})

    def answer(request: httpx.Request) -> httpx.Response:
        if "alpha" in request.url.path:
            return httpx.Response(200, json={"message": "Moved Permanently", "url": "x"})
        return fake(request)

    pages, error = await drain(flavor, make_fetcher(answer), repos=[A, B])
    assert error is None
    assert "repository acme/alpha" in pages[0].warnings[0] and "not a list" in pages[0].warnings[0]
    assert pages[1].records and pages[1].cursor is not None


@BOTH
async def test_a_failure_half_way_through_a_repository_leaves_its_cursor_alone(
    flavor: Flavor, small_pages: None
) -> None:
    fake = FakeGitHub(flavor, {A: rows(flavor, A, 12), B: rows(flavor, B, 2)}, fail={(A, 3): 502})
    kept = "2026-11-25T00:00:00+00:00"
    pages = await pages_of(flavor, fake, repos=[A, B], cursor={"repos": {A: kept}})
    assert [len(p.records) for p in pages] == [5, 5, 0, 2]
    assert pages[2].warnings and pages[2].resume is not None and pages[2].resume["repo"] == B
    assert pages[0].cursor is None and pages[1].cursor is None
    assert pages[3].cursor == {"repos": {A: kept, B: ago(hours=1).isoformat()}}


@BOTH
async def test_every_repository_failing_raises_source_error_after_the_warning_pages(
    flavor: Flavor,
) -> None:
    fake = FakeGitHub(flavor, {r: [] for r in REPOS}, fail={(r, None): 404 for r in REPOS})
    pages, error = await drain(flavor, make_fetcher(fake))
    assert isinstance(error, SourceError)
    assert "every partition failed: acme/alpha, acme/beta, acme/gamma" in str(error)
    assert len(pages) == 3 and all(len(p.warnings) == 1 for p in pages)
    assert [p.resume is None for p in pages] == [False, False, True]
    assert all(p.cursor is None for p in pages)


@BOTH
async def test_budget_exhausted_is_never_a_warning(flavor: Flavor) -> None:
    fake = FakeGitHub(flavor, {r: rows(flavor, r, 2) for r in REPOS}, limited_from=2)
    pages, error = await drain(flavor, make_fetcher(fake))
    assert isinstance(error, BudgetExhaustedError) and error.retry_in_s == 600
    assert [p.warnings for p in pages] == [()]  # A was read; no warning page for B
    assert pages[-1].cursor is not None
    assert pages[-1].resume == {
        "repo": B,
        "next": None,
        "newest": None,
        "since": None,
        "pages": 0,
        "validators": None,
    }


@BOTH
async def test_budget_stop_resumes_at_the_saved_next_link(
    flavor: Flavor, db: Database, tmp_path: Path, small_pages: None
) -> None:
    add_source(db, flavor, [A])
    listing = rows(flavor, A, 14)  # pages of 5, 5, 4
    fake = FakeGitHub(flavor, {A: listing}, limited_from=3)  # the third request is refused
    fetcher = make_fetcher(fake, db)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(RetryLater) as deferred:
        await intake.run_source(db, fetcher, settings, flavor.name, clock=lambda: NOW)
    assert deferred.value.delay_s == 600
    row = stored(db, Source)[0]
    assert row.cursor is None and row.resume["next"].endswith("page=3")
    assert len(stored(db, Item)) == 10
    assert stored(db, SourceRun)[0].outcome == "partial"

    fake.limited_from = None
    fake.seen.clear()
    run = await intake.run_source(db, fetcher, settings, flavor.name, clock=lambda: NOW)
    assert fake.seen == [(A, 3, False)]  # page 3 of the same repository, nothing before it
    assert (run.outcome, run.items_new) == ("ok", 4)
    row = stored(db, Source)[0]
    assert row.resume is None and row.cursor == {"repos": {A: ago(hours=1).isoformat()}}
    assert len(stored(db, Item)) == 14
    await fetcher.aclose()


async def test_rate_limit_zero_stores_this_page_then_defers(
    db: Database, tmp_path: Path, small_pages: None
) -> None:
    add_source(db, ISSUES, [A, B])
    fake = FakeGitHub(
        ISSUES, {A: rows(ISSUES, A, 8), B: rows(ISSUES, B, 2)}, zero_on=1
    )  # the answer to the first request is the last the quota allows
    fetcher = make_fetcher(fake, db)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(RetryLater) as deferred:
        await intake.run_source(db, fetcher, settings, "github_issues", clock=lambda: NOW)
    assert 3000 < deferred.value.delay_s <= 3600
    assert len(fake.requests) == 1  # the host is closed: no second request was sent
    assert len(stored(db, Item)) == 5  # the page in hand was stored
    row = stored(db, Source)[0]
    assert row.resume["repo"] == A and row.resume["next"].endswith("page=2")
    assert stored(db, SourceRun)[0].outcome == "partial"
    await fetcher.aclose()


# --- the budget of the hour ------------------------------------------------------------------


async def test_the_hourly_budget_of_fifty_defers_a_long_run_and_goes_on_later(
    db: Database, tmp_path: Path, small_pages: None
) -> None:
    add_source(db, ISSUES, [A])
    fake = FakeGitHub(ISSUES, {A: rows(ISSUES, A, 60 * 5, step=timedelta(minutes=1))})
    clock = [0.0]

    async def no_sleep(_: float) -> None:
        return None

    fetcher = Fetcher(  # the real policy for api.github.com: 50 an hour, anonymous
        db=db,
        transport=httpx.MockTransport(fake),
        policies={"api.github.com": HostPolicy(0.0, 50)},
        retries=0,
        sleep=no_sleep,
        clock=lambda: clock[0],
    )
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    with pytest.raises(RetryLater) as deferred:
        await intake.run_source(
            db, fetcher, settings, "github_issues", clock=lambda: NOW, max_pages=100
        )
    assert len(fake.requests) == 50 and len(stored(db, Item)) == 250
    assert deferred.value.delay_s > 3000
    clock[0] += 3601
    run = await intake.run_source(db, fetcher, settings, "github_issues", clock=lambda: NOW)
    assert run.outcome == "ok" and len(stored(db, Item)) == 300
    assert fake.seen[50] == (A, 51, False)  # it went on at page 51, not at page 1
    await fetcher.aclose()


# --- end to end through run_source -------------------------------------------------------------


def add_source(db: Database, flavor: Flavor, repos: list[str]) -> None:
    with db.write() as s:
        s.add(
            Source(
                key=flavor.name,
                name=flavor.name,
                role="problem" if flavor is ISSUES else "technology",
                connector=flavor.name,
                config={"repos": repos},
                state="active",
                interval_s=6 * 3600,
                created_at=NOW,
                hosts=["api.github.com", "github.com"],
            )
        )


def stored(db: Database, model: Any) -> list[Any]:
    with db.read() as s:
        rows_ = list(s.scalars(select(model)))
        s.expunge_all()
        return rows_


@BOTH
async def test_a_run_stores_every_row_and_a_second_run_stores_nothing_again(
    flavor: Flavor, db: Database, tmp_path: Path, small_pages: None
) -> None:
    add_source(db, flavor, [A, B])
    fake = FakeGitHub(flavor, {A: rows(flavor, A, 8), B: rows(flavor, B, 8)})
    fetcher = make_fetcher(fake, db)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(db, fetcher, settings, flavor.name, clock=lambda: NOW)
    assert (run.outcome, run.complete, run.pages, run.items_new) == ("ok", True, 4, 16)
    assert stored(db, Source)[0].resume is None
    assert len(stored(db, ItemSource)) == 16
    again = await intake.run_source(db, fetcher, settings, flavor.name, clock=lambda: NOW)
    assert (again.outcome, again.items_new) == ("ok", 0)  # the newest row of each, seen again
    assert len(stored(db, Item)) == 16
    await fetcher.aclose()


async def test_issue_evidence_and_observations_reach_the_store(
    db: Database, tmp_path: Path
) -> None:
    add_source(db, ISSUES, [A])
    listing = [
        issue_row(A, 3, ago(hours=1), pr=True),
        issue_row(A, 2, ago(hours=2), comments=4, plus=2, body="It hangs on boot."),
        issue_row(A, 1, ago(hours=3)),
    ]
    fake = FakeGitHub(ISSUES, {A: listing})
    fetcher = make_fetcher(fake, db)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(db, fetcher, settings, "github_issues", clock=lambda: NOW)
    assert (run.outcome, run.items_new) == ("ok", 2)  # the pull request is not an item
    quotes = {e.quote: e for e in stored(db, DemandEvidence)}
    assert set(quotes) == {"Issue 2\n\nIt hangs on boot.", "Issue 1\n\nBody of issue 1"}
    evidence = quotes["Issue 2\n\nIt hangs on boot."]
    assert evidence.author_key == "github:user2"
    assert evidence.url == f"https://github.com/{A}/issues/2" and evidence.domain == "github.com"
    seen = {(o.kind, o.value_num) for o in stored(db, Observation)}
    assert {("comments", 4.0), ("reactions_plus_one", 2.0), ("comments", 0.0)} <= seen
    # The pull request still moved the cursor: it was read.
    assert stored(db, Source)[0].cursor == {"repos": {A: ago(hours=1).isoformat()}}
    await fetcher.aclose()


async def test_a_release_that_cannot_be_read_is_kept_whole_and_shown(
    db: Database, tmp_path: Path
) -> None:
    add_source(db, RELEASES, [A])
    bad = release_row(A, 2, ago(hours=2))
    del bad["tag_name"]
    fake = FakeGitHub(RELEASES, {A: [release_row(A, 3, ago(hours=1)), bad]})
    fetcher = make_fetcher(fake, db)
    settings = Settings(data_dir=tmp_path, db_path=tmp_path / "tnl.db")
    run = await intake.run_source(db, fetcher, settings, "github_releases", clock=lambda: NOW)
    assert (run.outcome, run.rejected, run.items_new) == ("partial", 1, 1)
    (kept,) = stored(db, RejectedRecord)
    assert "tag_name" in kept.reason
    await fetcher.aclose()
